use gpui::{
    App, Bounds, Context, FocusHandle, KeyDownEvent, QuitMode, Window, WindowBounds, WindowOptions,
    div, prelude::*, px, rgb, size,
};
use workflow_core::{Input, run};

struct Editor {
    focus: FocusHandle,
    text: String,
    result: String,
}

impl Editor {
    fn measure(&mut self, _: &mut Window, cx: &mut Context<Self>) {
        self.result = match run(&Input {
            text: self.text.clone(),
        }) {
            Ok(value) => format!("{} characters · {} words", value.characters, value.words),
            Err(message) => message.to_owned(),
        };
        cx.notify();
    }
}

impl Render for Editor {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        div()
            .size_full()
            .flex()
            .flex_col()
            .p_6()
            .gap_4()
            .bg(rgb(0x142326))
            .text_color(rgb(0xf3f7f6))
            .track_focus(&self.focus)
            .on_key_down(cx.listener(|this, event: &KeyDownEvent, window, cx| {
                match event.keystroke.key.as_str() {
                    "enter" => this.measure(window, cx),
                    "backspace" => {
                        this.text.pop();
                    }
                    "escape" => {
                        this.text.clear();
                        this.result.clear();
                    }
                    _ => {
                        if let Some(s) = &event.keystroke.key_char {
                            if this.text.len() + s.len() <= 4096 {
                                this.text.push_str(s);
                            }
                        }
                    }
                }
                cx.notify();
            }))
            .child(div().text_xl().child("Measure text"))
            .child("Type a line, then press Return. Escape clears the field.")
            .child(
                div()
                    .p_4()
                    .bg(rgb(0x25383b))
                    .rounded_md()
                    .child(self.text.clone()),
            )
            .child(
                div()
                    .id("measure")
                    .cursor_pointer()
                    .rounded_md()
                    .p_3()
                    .bg(rgb(0x106a59))
                    .child("Measure")
                    .on_click(cx.listener(|this, _, window, cx| this.measure(window, cx))),
            )
            .child(div().text_lg().child(self.result.clone()))
    }
}

fn main() {
    if std::env::args().nth(1).as_deref() == Some("--version") {
        println!("{}", env!("CARGO_PKG_VERSION"));
        return;
    }
    gpui_platform::application()
        .with_quit_mode(QuitMode::LastWindowClosed)
        .run(move |cx| {
            let bounds = Bounds::centered(None, size(px(620.), px(380.)), cx);
            cx.open_window(
                WindowOptions {
                    window_bounds: Some(WindowBounds::Windowed(bounds)),
                    ..Default::default()
                },
                move |window, cx: &mut App| {
                    window.set_window_title("Workflow library");
                    let focus = cx.focus_handle();
                    window.focus(&focus, cx);
                    cx.new(|_| Editor {
                        focus,
                        text: String::new(),
                        result: String::new(),
                    })
                },
            )
            .detach_and_log_err(cx);
            cx.activate(true);
        });
}
