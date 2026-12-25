//! A reusable desktop host. One prebuilt GPUI binary can run any starter.
use gpui::{
    App, Bounds, Context, QuitMode, Window, WindowBounds, WindowOptions, div, prelude::*, px, rgb,
    size,
};
use std::io::{self, Read};
use url::Url;

struct AppWindow {
    account: Option<Url>,
    text: Option<String>,
}

impl Render for AppWindow {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        let mut surface = div()
            .size_full()
            .bg(rgb(0x17191d))
            .text_color(rgb(0xf4f4f5))
            .flex()
            .justify_between()
            .items_start()
            .p_4();
        surface = surface.child(div().flex_1().children(self.text.clone()));
        if let Some(account) = &self.account {
            let link = account.clone();
            return surface.child(
                div()
                    .id("account")
                    .tab_index(0)
                    .cursor_pointer()
                    .rounded_md()
                    .p_2()
                    .hover(|style| style.bg(rgb(0x30343b)))
                    .child("Account")
                    .on_click(move |_, _, cx| cx.open_url(link.as_str()))
                    .on_key_down({
                        let link = account.clone();
                        move |event, _, cx| {
                            if matches!(event.keystroke.key.as_str(), "enter" | "space") {
                                cx.open_url(link.as_str());
                            }
                        }
                    }),
            );
        }
        surface
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let title = std::env::args()
        .nth(1)
        .unwrap_or_else(|| "Application".into());
    let account = std::env::var("APP_WEB_URL")
        .ok()
        .and_then(|value| Url::parse(&value).ok())
        .filter(|url| {
            url.scheme() == "https"
                && url.host().is_some()
                && url.username().is_empty()
                && url.password().is_none()
        })
        .map(|mut url| {
            url.set_fragment(Some("account"));
            url
        });
    let text = if std::env::args().nth(2).as_deref() == Some("--stdin") {
        let status: serde_json::Value =
            serde_json::from_reader(io::stdin().lock().take(1024 * 1024))?;
        status["view"]["text"].as_str().map(str::to_owned)
    } else {
        None
    };
    gpui_platform::application()
        .with_quit_mode(QuitMode::LastWindowClosed)
        .run(move |cx| {
            let bounds = Bounds::centered(None, size(px(960.), px(640.)), cx);
            cx.open_window(
                WindowOptions {
                    window_bounds: Some(WindowBounds::Windowed(bounds)),
                    ..Default::default()
                },
                move |window, cx: &mut App| {
                    window.set_window_title(&title);
                    cx.new(|_| AppWindow { account, text })
                },
            )
            .detach_and_log_err(cx);
            cx.activate(true);
        });
    Ok(())
}
