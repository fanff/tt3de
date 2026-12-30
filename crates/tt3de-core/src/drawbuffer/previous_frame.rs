//! The canvas of the previous frame, as TTSL shaders read it (``tt_previous*``).
//!
//! [`super::drawbuffer::DrawBuffer`] owns the cells. Each thread that shades binds them
//! for the duration of its work with [`bind_previous_frame`]; the compiled shader then
//! reaches them through [`previous_cell_at_uv`] and [`previous_cell_at`].

use std::cell::Cell;
use std::marker::PhantomData;

use super::drawbuffer::{CanvasCell, Color};
use super::glyphset::SPACE;

/// What a shader reads when there is no previous frame.
pub const NO_PREVIOUS_CELL: CanvasCell = CanvasCell {
    front_color: Color {
        r: 0,
        g: 0,
        b: 0,
        a: 0,
    },
    back_color: Color {
        r: 0,
        g: 0,
        b: 0,
        a: 0,
    },
    glyph: SPACE,
};

#[derive(Clone, Copy)]
struct BoundFrame {
    cells: *const CanvasCell,
    col_count: usize,
    row_count: usize,
}

thread_local! {
    static PREVIOUS_FRAME: Cell<Option<BoundFrame>> = const { Cell::new(None) };
}

/// Unbinds the previous frame of the calling thread when dropped.
pub struct PreviousFrameGuard<'a> {
    _cells: PhantomData<&'a [CanvasCell]>,
    /// The binding is per thread: the guard must be dropped where it was made.
    _not_send: PhantomData<*const ()>,
}

impl Drop for PreviousFrameGuard<'_> {
    fn drop(&mut self) {
        PREVIOUS_FRAME.with(|frame| frame.set(None));
    }
}

/// Make `cells` (row by row, row 0 at the top) the previous frame of the shaders run by
/// the calling thread, until the guard is dropped. `None`: there is no previous frame.
pub fn bind_previous_frame(
    cells: Option<&[CanvasCell]>,
    col_count: usize,
    row_count: usize,
) -> PreviousFrameGuard<'_> {
    let bound = cells
        .filter(|cells| !cells.is_empty() && cells.len() == col_count * row_count)
        .map(|cells| BoundFrame {
            cells: cells.as_ptr(),
            col_count,
            row_count,
        });
    PREVIOUS_FRAME.with(|frame| frame.set(bound));
    PreviousFrameGuard {
        _cells: PhantomData,
        _not_send: PhantomData,
    }
}

/// Index of the cell that contains `x`, clamped to `0..count`; NaN gives 0.
fn cell_index(x: f32, count: usize) -> usize {
    // a float to int `as` cast goes toward zero, saturates, and turns NaN into 0
    (x as usize).min(count - 1)
}

fn read_cell(position: impl FnOnce(&BoundFrame) -> (f32, f32)) -> CanvasCell {
    let Some(frame) = PREVIOUS_FRAME.with(|frame| frame.get()) else {
        return NO_PREVIOUS_CELL;
    };
    let (x, y) = position(&frame);
    let col = cell_index(x, frame.col_count);
    let row = cell_index(y, frame.row_count);
    // Safety: the guard keeps the slice borrowed while it is bound, and `col`, `row` are
    // inside its `col_count * row_count` cells.
    unsafe { *frame.cells.add(row * frame.col_count + col) }
}

/// Cell of the previous frame at `(u, v)`, 0..1 over the canvas, `v = 0` at the top.
pub fn previous_cell_at_uv(u: f32, v: f32) -> CanvasCell {
    read_cell(|frame| (u * frame.col_count as f32, v * frame.row_count as f32))
}

/// Cell of the previous frame at `(column, row)`, as ``tt_FragCoord`` counts them.
pub fn previous_cell_at(col: f32, row: f32) -> CanvasCell {
    read_cell(|_| (col, row))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 3 columns, 2 rows; the glyph of a cell is its index.
    fn cells() -> Vec<CanvasCell> {
        (0..6)
            .map(|i| CanvasCell::new(Color::new(i, 0, 0, 255), Color::new(0, i, 0, 255), i))
            .collect()
    }

    #[test]
    fn without_a_previous_frame_reads_are_empty() {
        let _guard = bind_previous_frame(None, 3, 2);
        let cell = previous_cell_at_uv(0.5, 0.5);
        assert_eq!(cell.front_color, Color::new(0, 0, 0, 0));
        assert_eq!(cell.back_color, Color::new(0, 0, 0, 0));
        assert_eq!(cell.glyph, SPACE);
    }

    #[test]
    fn cell_centers_read_their_own_cell() {
        let cells = cells();
        let _guard = bind_previous_frame(Some(&cells), 3, 2);
        for row in 0..2 {
            for col in 0..3 {
                let expected = (row * 3 + col) as u8;
                let (x, y) = (col as f32, row as f32);
                let by_uv = previous_cell_at_uv((x + 0.5) / 3.0, (y + 0.5) / 2.0);
                assert_eq!(by_uv.glyph, expected);
                assert_eq!(previous_cell_at(x, y).glyph, expected);
            }
        }
    }

    #[test]
    fn reads_outside_are_clamped_to_the_edges() {
        let cells = cells();
        let _guard = bind_previous_frame(Some(&cells), 3, 2);
        assert_eq!(previous_cell_at_uv(-1.0, -0.1).glyph, 0);
        assert_eq!(previous_cell_at_uv(1.0, 1.0).glyph, 5);
        assert_eq!(previous_cell_at(-1.0, 1.0).glyph, 3);
        assert_eq!(previous_cell_at(99.0, 0.0).glyph, 2);
        assert_eq!(previous_cell_at(f32::NAN, f32::INFINITY).glyph, 3);
    }

    #[test]
    fn dropping_the_guard_unbinds_the_frame() {
        let cells = cells();
        drop(bind_previous_frame(Some(&cells), 3, 2));
        assert_eq!(previous_cell_at(2.0, 1.0).glyph, SPACE);
    }
}
