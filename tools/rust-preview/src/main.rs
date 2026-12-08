use percent_encoding::percent_decode_str;
use std::{env, fs, path::PathBuf, thread};
use tao::{
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoop},
    window::WindowBuilder,
};
use wry::WebViewBuilder;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let Some(arg) = env::args_os().nth(1) else {
        eprintln!("Usage: gpu2threejs-preview <preview.html | model.glb | model.gltf | URL>");
        std::process::exit(2);
    };
    let value = arg.to_string_lossy().to_string();
    if value.starts_with("http://") || value.starts_with("https://") {
        return run_window(value);
    }
    let path = PathBuf::from(&arg).canonicalize()?;
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if ext == "gltf" {
        eprintln!("Standalone .gltf with external files is not supported yet; export as a single-file .glb or use a browser preview URL.");
        std::process::exit(2);
    }
    if ext == "glb" {
        return run_model_server(path);
    }
    if ext == "html" || ext == "htm" {
        return serve_preview(path);
    }
    let file_url = url::Url::from_file_path(path).map_err(|_| "invalid preview path")?;
    run_window(file_url.to_string())
}

fn serve_preview(entry: PathBuf) -> Result<(), Box<dyn std::error::Error>> {
    let root = entry
        .parent()
        .ok_or("preview has no parent directory")?
        .to_path_buf();
    let entry_name = entry
        .file_name()
        .and_then(|s| s.to_str())
        .ok_or("invalid preview filename")?;
    let server = tiny_http::Server::http("127.0.0.1:0").map_err(|e| e.to_string())?;
    let addr = server
        .server_addr()
        .to_ip()
        .ok_or("local HTTP server did not bind TCP")?;
    let target = format!("http://{addr}/{}", encode_query(entry_name));
    thread::spawn(move || {
        for request in server.incoming_requests() {
            let route = request
                .url()
                .split('?')
                .next()
                .unwrap_or("/")
                .trim_start_matches('/');
            let decoded = percent_decode_str(route).decode_utf8_lossy();
            let requested = root.join(decoded.as_ref());
            let resolved = requested
                .canonicalize()
                .ok()
                .filter(|p| p.starts_with(&root));
            let (body, mime, status) =
                match resolved.and_then(|p| fs::read(&p).ok().map(|bytes| (p, bytes))) {
                    Some((path, bytes)) => (bytes, content_type(&path), tiny_http::StatusCode(200)),
                    None => (
                        b"Preview asset not found".to_vec(),
                        "text/plain; charset=utf-8",
                        tiny_http::StatusCode(404),
                    ),
                };
            let response = tiny_http::Response::from_data(body)
                .with_status_code(status)
                .with_header(
                    tiny_http::Header::from_bytes(&b"Content-Type"[..], mime.as_bytes()).unwrap(),
                );
            let _ = request.respond(response);
        }
    });
    run_window(target)
}

fn content_type(path: &std::path::Path) -> &'static str {
    match path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase()
        .as_str()
    {
        "html" | "htm" => "text/html; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "json" => "application/json",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "svg" => "image/svg+xml",
        "css" => "text/css; charset=utf-8",
        "glb" => "model/gltf-binary",
        "gltf" => "model/gltf+json",
        _ => "application/octet-stream",
    }
}

fn run_model_server(model: PathBuf) -> Result<(), Box<dyn std::error::Error>> {
    let viewer = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("viewer.html");
    let html = fs::read_to_string(viewer)?;
    let viewer_js = fs::read(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("viewer.bundle.js"))?;
    let model_name = model
        .file_name()
        .and_then(|x| x.to_str())
        .unwrap_or("model.glb");
    let model_bytes = fs::read(&model)?;
    let server = tiny_http::Server::http("127.0.0.1:0").map_err(|e| e.to_string())?;
    let addr = server
        .server_addr()
        .to_ip()
        .ok_or("local HTTP server did not bind TCP")?;
    let base = format!("http://{addr}");
    let model_url = format!("{base}/model/{}", encode_query(model_name));
    let model_content_type = if model
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|s| s.eq_ignore_ascii_case("gltf"))
    {
        "model/gltf+json"
    } else {
        "model/gltf-binary"
    };
    thread::spawn(move || {
        for request in server.incoming_requests() {
            let (body, content_type) = match request.url().split('?').next().unwrap_or("/") {
                "/" => (html.as_bytes().to_vec(), "text/html; charset=utf-8"),
                "/viewer.bundle.js" => (viewer_js.clone(), "text/javascript; charset=utf-8"),
                path if path.starts_with("/model/") => (model_bytes.clone(), model_content_type),
                _ => (b"Not found".to_vec(), "text/plain"),
            };
            let response = tiny_http::Response::from_data(body).with_header(
                tiny_http::Header::from_bytes(&b"Content-Type"[..], content_type.as_bytes())
                    .unwrap(),
            );
            let _ = request.respond(response);
        }
    });
    run_window(format!("{base}/?model={model_url}"))
}
fn encode_query(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' | b'/' | b':' => {
                (b as char).to_string()
            }
            _ => format!("%{b:02X}"),
        })
        .collect()
}

fn run_window(target: String) -> Result<(), Box<dyn std::error::Error>> {
    let event_loop = EventLoop::new();
    let window = WindowBuilder::new()
        .with_title("gpu2threejs model preview")
        .with_inner_size(tao::dpi::LogicalSize::new(1280.0, 860.0))
        .build(&event_loop)?;
    let _webview = WebViewBuilder::new().with_url(&target).build(&window)?;
    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        if let Event::WindowEvent {
            event: WindowEvent::CloseRequested,
            ..
        } = event
        {
            *control_flow = ControlFlow::Exit;
        }
    });
}
