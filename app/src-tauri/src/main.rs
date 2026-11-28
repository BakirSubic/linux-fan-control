// Fan Control desktop app: a window + tray icon around the fan-control daemon.
// The daemon (root) does the hardware work; this app only talks to its local API.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{env, fs, path::PathBuf, time::Duration};
use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, WindowEvent,
};

const PROFILES: [(&str, &str); 3] = [("silent", "Silent"), ("balanced", "Balanced"), ("performance", "Performance")];

fn api_port() -> u16 {
    env::var("FANCTL_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(8765)
}

fn request(method: &str, path: &str, body: Option<&str>, client: &str) -> Result<String, String> {
    if !path.starts_with("/api/") {
        return Err("invalid path".into());
    }
    let url = format!("http://127.0.0.1:{}{}", api_port(), path);
    let agent = ureq::AgentBuilder::new().timeout(Duration::from_secs(3)).build();
    let resp = match method {
        "GET" => agent.get(&url).call(),
        "POST" => agent
            .post(&url)
            .set("Content-Type", "application/json")
            .set("X-Client", client)
            .send_string(body.unwrap_or("{}")),
        _ => return Err("invalid method".into()),
    };
    match resp {
        Ok(r) => r.into_string().map_err(|e| e.to_string()),
        Err(ureq::Error::Status(code, r)) => Err(format!("HTTP {code}: {}", r.into_string().unwrap_or_default())),
        Err(e) => Err(format!("daemon unreachable: {e}")),
    }
}

#[tauri::command]
async fn api_request(method: String, path: String, body: Option<String>, client: String) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || request(&method, &path, body.as_deref(), &client))
        .await
        .map_err(|e| e.to_string())?
}

fn autostart_file() -> Option<PathBuf> {
    let base = env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".config")))?;
    Some(base.join("autostart").join("fan-control.desktop"))
}

#[tauri::command]
fn get_autostart() -> bool {
    autostart_file().map(|p| p.exists()).unwrap_or(false)
}

#[tauri::command]
fn set_autostart(enabled: bool) -> Result<(), String> {
    let path = autostart_file().ok_or("no config dir")?;
    if enabled {
        let exe = env::current_exe().map_err(|e| e.to_string())?;
        fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
        let entry = format!(
            "[Desktop Entry]\nType=Application\nName=Fan Control\nExec=\"{}\" --minimized\nIcon=fan-control\nX-GNOME-Autostart-enabled=true\n",
            exe.display()
        );
        fs::write(&path, entry).map_err(|e| e.to_string())
    } else if path.exists() {
        fs::remove_file(&path).map_err(|e| e.to_string())
    } else {
        Ok(())
    }
}

fn show_main(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

fn main() {
    let minimized = env::args().any(|a| a == "--minimized");
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| show_main(app)))
        .invoke_handler(tauri::generate_handler![api_request, get_autostart, set_autostart])
        .setup(move |app| {
            let show = MenuItem::with_id(app, "show", "Open Fan Control", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let sep1 = PredefinedMenuItem::separator(app)?;
            let sep2 = PredefinedMenuItem::separator(app)?;
            let profile_items = PROFILES
                .iter()
                .map(|(id, name)| MenuItem::with_id(app, format!("profile:{id}"), format!("Profile: {name}"), true, None::<&str>))
                .collect::<Result<Vec<_>, _>>()?;
            let mut items: Vec<&dyn tauri::menu::IsMenuItem<tauri::Wry>> = vec![&show, &sep1];
            for p in &profile_items {
                items.push(p);
            }
            items.push(&sep2);
            items.push(&quit);
            let menu = Menu::with_items(app, &items)?;

            TrayIconBuilder::with_id("main")
                .icon(app.default_window_icon().cloned().expect("app icon"))
                .tooltip("Fan Control")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => show_main(app),
                    "quit" => app.exit(0),
                    id if id.starts_with("profile:") => {
                        let body = format!("{{\"name\":\"{}\"}}", &id[8..]);
                        std::thread::spawn(move || {
                            let _ = request("POST", "/api/profile", Some(&body), "app-tray");
                        });
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        show_main(tray.app_handle());
                    }
                })
                .build(app)?;

            if !minimized {
                show_main(app.handle());
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window keeps the app in the tray.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running Fan Control");
}
