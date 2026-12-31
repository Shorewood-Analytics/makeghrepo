"""Optional local launch dialog. Calls the same plan and gh transport as the console."""

from queue import Empty, SimpleQueue
from threading import Thread

from .cloud.api import Blocked
from .cloud.launch import Plan, launch


def show(owner: str, collection: str) -> None:
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError:
        raise Blocked("The optional dialog needs Tk. The console needs only gh.") from None
    try:
        window = tk.Tk()
    except tk.TclError:
        raise Blocked("No desktop display available. Use makeghrepo NAME.") from None
    window.title("New workflow library")
    panel = ttk.Frame(window, padding=20)
    panel.pack(expand=True, fill="both")
    panel.columnconfigure(1, weight=1)
    panel.rowconfigure(4, weight=1)
    fields = []
    for row, (label, value) in enumerate((("Owner", owner), ("Repository", ""))):
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        field = ttk.Entry(panel)
        field.insert(0, value)
        field.grid(row=row, column=1, sticky="ew", pady=4)
        fields.append(field)
    fields[1].focus()
    ttk.Label(panel, text="Creates a public library and a private companion.").grid(
        row=2, columnspan=2, sticky="w", pady=8
    )
    output = tk.Text(panel, width=76, height=15, wrap="word", state="disabled")
    output.grid(row=4, columnspan=2, sticky="nsew", pady=(12, 0))
    messages = SimpleQueue()

    def write(message):
        output.configure(state="normal")
        output.insert("end", message + "\n")
        output.see("end")
        output.configure(state="disabled")

    def run(plan):
        try:
            launch(plan, messages.put)
        except Blocked as exc:
            messages.put(str(exc))
        except ValueError, KeyError, TypeError, OSError:
            messages.put(
                "Could not verify the response or receipt. Check the target before resuming."
            )
        finally:
            messages.put(None)

    def drain():
        try:
            while (message := messages.get_nowait()) is not None:
                write(message)
            button.configure(state="normal")
        except Empty:
            window.after(100, drain)

    def start():
        try:
            plan = Plan(name=fields[1].get(), owner=fields[0].get(), collection=collection)
        except ValueError as exc:
            write(str(exc))
            return
        button.configure(state="disabled")
        Thread(target=run, args=(plan,), daemon=True).start()
        drain()

    button = ttk.Button(panel, text="Create or resume", command=start)
    button.grid(row=3, column=1, sticky="e")
    window.mainloop()
