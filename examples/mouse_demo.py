"""Every mouse control in vir-tui, on made-up data. Nothing is read or
written. Run it from a checkout:

    PYTHONPATH=src python examples/mouse_demo.py
"""

import curses

import vir_tui

BOOKS = [
    vir_tui.ReviewItem(
        id=str(i),
        label=f"Example Book {i:02d}",
        detail="\n".join(f"Detail line {n} of book {i}" for n in range(1, 61)),
        diff=vir_tui.DiffView(f"title: Exmaple {i}\n", f"title: Example {i}\n"),
    )
    for i in range(1, 41)
]


def panel() -> None:
    """A host-drawn widget: its own HitMap, redrawn and remapped every turn."""
    colors = ["Red", "Green", "Blue"]
    picked = "nothing yet"

    def run(screen: curses.window) -> None:
        nonlocal picked
        while True:
            screen.erase()
            hits = vir_tui.HitMap(*screen.getmaxyx())
            vir_tui.safe_addstr(screen, 1, 2, f"Picked: {picked}", 0)
            x = 2
            for name in [*colors, "Back"]:
                button = f"[ {name} ]"
                vir_tui.safe_addstr(screen, 3, x, button, curses.A_BOLD)
                hits.add(3, x, 1, len(button), name)
                x += len(button) + 2
            screen.refresh()
            key = screen.get_wch()
            if key in ("q", "\x1b"):
                return
            if key == curses.KEY_MOUSE and (event := vir_tui.read_mouse()):
                name = hits.at(event.y, event.x) if event.activates else None
                if name == "Back":
                    return
                picked = name or picked

    if (screen := vir_tui.open_screen()) is not None:
        run(screen)


def main() -> None:
    labels = [
        "Pager",
        "Prompt",
        "Yes/No question",
        "Dangerous question",
        "Review queue",
        "Long menu with a filter",
        "Host-drawn panel",
        "Notice and pause",
        "Quit",
    ]
    with vir_tui.interactive_session():
        while True:
            choice = vir_tui.tui_select("Mouse demo", [("Widgets", labels)])
            if choice in (None, vir_tui.INVALID):
                return
            try:
                match labels[choice[1]]:
                    case "Pager":
                        text = "\n".join(
                            f"Line {i}: " + "word " * 40 for i in range(200)
                        )
                        vir_tui.tui_page("Pager", text)
                    case "Prompt":
                        got = vir_tui.ask("Click to move the cursor", "日本語 and text")
                        vir_tui.flash(f"You entered: {got}")
                    case "Yes/No question":
                        vir_tui.flash(f"Answer: {vir_tui.confirm('Continue?')}")
                    case "Dangerous question":
                        question = "Erase the imaginary library? This cannot be undone"
                        answer = vir_tui.confirm(question, danger=True)
                        vir_tui.flash(f"Answer: {answer} (nothing was erased)")
                    case "Review queue":
                        results = vir_tui.review_queue("Review", BOOKS)
                        if results is None:
                            vir_tui.flash("Cancelled")
                        else:
                            done = sum(r.decision != "pending" for r in results)
                            vir_tui.flash(f"Committed, {done} decided")
                    case "Long menu with a filter":
                        names = [book.label for book in BOOKS]
                        vir_tui.tui_select("Type to filter", [("Books", names)])
                    case "Host-drawn panel":
                        panel()
                    case "Notice and pause":
                        vir_tui.flash("Click anywhere")
                        vir_tui.pause()
                    case _:
                        return
            except vir_tui.CancelledError:
                vir_tui.flash("Cancelled")


if __name__ == "__main__":
    main()
