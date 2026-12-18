# Reader

MeManga has a built-in reader for the chapters you have downloaded. Open a
series from the **Library** and choose **Read** on a downloaded chapter, or
use **Resume reading** on the card at the top of the Library.

::: info Changed in v0.6.0
In v0.5.0, **F** switched fit to width and zoom went up to 250%.
:::

## Page layouts

The toolbar has three layouts:

| Layout | How it shows a chapter |
|---|---|
| Continuous scroll | All pages stacked in one vertical scroll. |
| Single page | One page at a time. |
| Two-page spread | Two pages side by side. |

The layout is remembered for each series. You can also set it on the series'
page under **Reader layout**.

In a two-page spread, every wide page (a page wider than it is tall) is
shown alone, and by default so is the first page, so the pages pair as
printed.

![The reader showing page 1 of Blue Lock chapter 369, with the layout and zoom controls in the toolbar](/media/app-reader.png)

<small>The reader. Desktop app v0.6.0. The page shown is from Blue Lock, which belongs to its owners and appears only to demonstrate the reader. See [Using sources responsibly](../reference/sources#using-sources-responsibly).</small>

## View options

**View options** in the toolbar shows the choices for the current layout:

| Layout | Choices |
|---|---|
| Single page, two-page spread | **Direction**: Right to left or Left to right. **Fit**: Page, Width, Height or Original. |
| Two-page spread | Also **First page alone**. |
| Continuous scroll | **Strip width**: Narrow, Medium, Wide or Window. **Page gap**: None or Small. |

A choice applies to the series you are reading. **Use as default for all
series** makes the current choices the default for series without choices
of their own, and **Reset this series** makes the series follow the default
again. The defaults are the `reader` keys in the
[settings reference](../reference/config#reader).

The default direction is **right to left**, as manga are read: the lower
page number of a spread is on the right, and **Left** goes forward.

## Zoom

Use the zoom buttons in the toolbar, **+** and **-**, or the mouse wheel
with **Ctrl** held, which zooms around the pointer. Zoom goes from 50% to
400% in fixed steps, and **Ctrl+0** sets it back to 100%. In a very long
chapter in continuous scroll, the highest zoom can be lower.

In a single page or a two-page spread, **B**, **W**, **H** and **O** fit the
page, the width, the height or the original size. When a page is larger
than the window, drag it with the mouse to move around.

## Fullscreen

**F**, **F11** or the **Fullscreen** button in the toolbar fills the screen
with the reader. **Esc** leaves fullscreen, and so do F, F11 and the button.

- The toolbar and the bottom bar float over the page. They appear when you
  move the pointer to the top or bottom edge, while you use one of their
  controls, and when you press **Tab**.
- When a button on the page, such as **Retry**, has keyboard focus, the bar
  that would cover it stays hidden unless you are using one of its controls.
- The pointer hides while it rests on the page.
- Fullscreen stays on when you change chapters. It ends when you leave the
  reader or close MeManga, and when the window is taken out of fullscreen
  another way, such as by the system.

## Keyboard

These keys work in the reader. The app's other shortcuts are on the
[Keyboard](./keyboard) page.

| Key | Continuous scroll | Single page and two-page spread |
|---|---|---|
| Up, Down | Scroll half a screen | Scroll within the page |
| Space, Page Down | Scroll most of a screen down | Scroll down within a tall page, then the next page or spread |
| Shift+Space, Page Up | Scroll most of a screen up | Scroll up within a tall page, then the previous page or spread |
| Home, End | Top or bottom of the chapter | First or last page |
| Left, Right | Move across a page wider than the window | Previous or next page or spread in the reading direction: with right to left, **Left** goes forward |
| N, P | Next or previous chapter | Next or previous chapter |
| G | Go to a page | Go to a page |
| +, =, - | Zoom in or out | Zoom in or out |
| B, W, H, O | — | Fit the page, the width, the height or the original size |
| F, F11 | Fullscreen on or off | Fullscreen on or off |
| R | Retry the pages on screen that did not load | Retry the pages on screen that did not load |
| Esc | Back to the series' page | Back to the series' page |

**Ctrl+0** sets the zoom back to 100%.

**Esc** goes back one step at a time: it first closes the page number field
or the **View options** menu, then leaves fullscreen, and then goes back to
the series' page.

When a button in the toolbar or the bottom bar has keyboard focus, the arrow
keys keep turning and scrolling. **Enter** activates the focused button.

**With the mouse,** in a single page or a two-page spread:

- The wheel scrolls within the page. At the page's edge, the next turn of
  the wheel goes to the next or previous page or spread.
- A click on the left or right third of the reading area, including the
  margin beside the page, turns to the page or spread on that side: with
  right to left, the left third goes forward. The middle third does
  nothing.
  [`reader.click_zones`](../reference/config#reader-click-zones) turns this
  off.
- The Back and Forward buttons of a mouse turn one page or spread.

## Moving between chapters

The next or previous chapter is the nearest one you have downloaded or can
[read online](#read-online). **Prev** and **Next** in the toolbar show only
when there is one, and they and the **N** and **P** keys open it from any
page. In continuous scroll, the end of the chapter also has a **Next:
Chapter N** button when there is a next chapter.

In a single page or a two-page spread, going forward on the last page shows
**End of Chapter N**, with **Next: Chapter N** for the next chapter, or
**The next chapter is not downloaded**, or **You are caught up** when the
series has no later chapter, and **Back to series**. When there is a
previous chapter, going back on the first page shows **Start of Chapter
N**, with **Previous: Chapter N**. On either panel, a second, separate key
press in the same direction opens that next or previous chapter; the end
panel's hint adds **reads online** when the next chapter opens online.

In continuous scroll, **Space**, **Page Down** or **Down** at the bottom of a
finished chapter shows **Press again for Chapter N** when there is a next
chapter, downloaded or read online. Press one of them again within a few
seconds to open it.

Holding down a key that turns or scrolls, the mouse wheel, clicks in the
reading area and the mouse's Back and Forward buttons never open another
chapter by themselves. The **Prev** and **Next** buttons and the chapter
buttons at the end and start of a chapter do, and so do **N** and **P**:
holding one of them down opens one chapter.

## Go to a page

The bottom bar shows the page you are on and a progress slider.

- Press **G** or click the page number, then type a page number and press
  **Enter**. **Esc** closes the field without moving.
- Drag the slider: while you hold it, the page number shows where you will
  land. The reader moves there when you let go. In a two-page spread, each
  step is one spread.

Going to a page is not reading it: going to the last page this way does not
mark the chapter read. Turn forward or press **End** to finish it.

## Where you left off

The reader saves your place in each chapter while you read and when you
leave it: the page and, in continuous scroll, how far down it you were.
When you open the chapter
again, it continues from about where you stopped.

A chapter counts as read when you reach its end:

- In continuous scroll, when you scroll forward to the end of the last
  page. A **Next** button below it does not count.
- In a single page or a two-page spread, when you turn forward onto the last
  page or press **End**.
- A chapter that fits in the window when it opens in continuous scroll, or
  that has only one page or spread in the other layouts, counts when it
  opens.

Changing the layout or the window size does not mark a chapter read. If the
end of a chapter came into view that way, a forward key or a turn of the
wheel down finishes it.

After that it opens from the first page again.

A chapter that counts as read can be sent to the trackers its series is
linked to. Your place in a chapter is never sent. See
[how progress is sent](../guide/trackers#how-progress-is-sent).

## Pages that do not load

A page that could not be loaded says so and has a **Retry** button.

- Click **Retry**, or press **R** to retry every such page on screen.
- **Tab** reaches the **Retry** buttons of the pages on screen and close to
  it, in page order, then the chapter buttons on the page, then the bottom
  bar. For a page further away, scroll to it first, or press **R** when it
  is on screen. **Enter** or **Space** on a focused **Retry** tries the page
  again. The arrow keys keep reading.

A page that is too large to show says so, with its size when it is known.
It has no **Retry** button.

## Prefetch the next chapter

In [manual mode](./library#auto-and-manual-mode) the next chapter may not be
downloaded yet when you finish the current one. With **Settings → Reader →
Prefetch the next chapter while reading** turned on, MeManga downloads the
next chapter in the background while you read, so **Next** keeps working.

This setting is off by default. In v0.6.0 it was under **Settings → Advanced
→ Reader**.

## Remove chapters after reading

With **Settings → Reader → Remove a chapter from this device after reading
it** turned on (in v0.6.0 this was **Settings → Advanced → Reader → Remove chapters
after reading**), a chapter's file is removed from your download folder after you finish it
in the reader. Your read progress is kept. The chapter's row still says
**Read** and has a **Download** button again, and the chapter is counted under
the **Not downloaded** filter.

This setting is off by default. When you leave the finished chapter, its file
is moved to the Recycle Bin on Windows or the Trash on macOS and Linux, so you
can restore it. If it cannot be moved there, it is kept.

## What the reader can open

The reader opens chapters in every format MeManga saves: PDF, EPUB, CBZ, ZIP
and image folders.

A chapter that takes a moment to open shows **Opening chapter…**. If you
choose another chapter meanwhile, the one you chose last opens. **N** and
**P** also work while a chapter is opening; that chapter is then not marked
read and does not become your place.

## Read online

With **Settings → Reader → Read online without downloading** turned on,
which is the default, a chapter you have not downloaded can be read from its
source while you are online. Its row says **reads online**, and **Read
online** in its menu opens it. The chapter opens at the first page that
arrives, and the other pages fill in as they load.

Nothing is saved to your download folder, and the chapter does not count as
downloaded. It is not marked read until every page has finished loading.
**Download this chapter**, next to the source's name in the reader,
downloads it. A chapter you have downloaded always opens from your device.
