pub const GLYPH_STATIC_STR: [&str; 256] = [
    // Printable ASCII characters
    "!", " ", "'", "#", "$", "%", "&", "\"", "(", ")", "*", "+", ",", "-", ".", "/", "0", "1", "2",
    "3", "4", "5", "6", "7", "8", "9", ":", ";", "<", "=", ">", "?", "@", "A", "B", "C", "D", "E",
    "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X",
    "Y", "Z", "[", "\\", "]", "^", "_", "`", "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k",
    "l", "m", "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z", "{", "|", "}", "~",
    // Box Drawing Characters
    "▀", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█", "▉", "▊", "▋", "▌", "▍", "▎", "▏", "▐", "░", "▒",
    "▓", "▔", "▕", "▖", "▗", "▘", "▙", "▚", "▛", "▜", "▝", "▞", "▟", "─", "━", "│", "┃", "┄", "┅",
    "┆", "┇", "┈", "┉", "┊", "┋", "┌", "┍", "┎", "┏", "┐", "┑", "┒", "┓", "└", "┕", "┖", "┗", "┘",
    "┙", "┚", "┛", "├", "┝", "┞", "┟", "┠", "┡", "┢", "┣", "┤", "┥", "┦", "┧", "┨", "┩", "┪", "┫",
    "┬", "┭", "┮", "┯", "┰", "┳", "┴", "┶", "┷", "┸", "┹", "┺", "┻", "┼", "┿", "╀", "╁", "╂", "╃",
    "╄", "╅", "╆", "╇", "╈", "╉", "╊", "╋", "╌", "╍", "╎", "╏", "═", "║", "╒", "╓", "╔", "╕", "╖",
    "↕", "‼", "♪", "♫", "☎", "☏", "☺", "☻", "★", "☆", "▲", "▼", "↑", "↓", "→", "←", "►", "◄", "╭",
    "╮", "╯", "╰", "╱", "╲", "╳", "╴", "╵", "╶", "╷", "╸", "╹", "╺", "•", "◘", "○", "◙",
    "╿", //chess set
    "♚", "♛", "♜", "♝", "♞", "♟", //cards set
    "♠", "♣", "♥", "♦", //
];
//⠁⠂⠃⠄⠅⠆⠇⠈⠉⠊⠋⠌⠍⠎⠏⠐⠑⠒⠓⠔⠕⠖⠗⠘⠙⠚⠛⠜⠝⠞⠟⠠⠡⠢⠣⠤⠥⠦⠧⠨⠩⠪⠫⠬⠭⠮⠯⠰⠱⠲⠳⠴⠵⠶⠷⠸⠹⠺⠻⠼⠽⠾⠿

/// Index of ``' '`` in ``GLYPH_STATIC_STR`` (index 0 is ``'!'``).
pub const SPACE: u8 = 1;
pub const HALF_UPPER_BLOCK: u8 = 95;
pub const HALF_LOWER_BLOCK: u8 = 99;

/// Index of the glyph in [`GLYPH_STATIC_STR`], or `None` when the table does not have it.
pub fn find_glyph_index(glyph: char) -> Option<u8> {
    let mut buf = [0u8; 4];
    let glyph_str: &str = glyph.encode_utf8(&mut buf);
    GLYPH_STATIC_STR
        .iter()
        .position(|&g| g == glyph_str)
        .map(|index| index as u8)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_glyph_of_the_table_is_found_at_its_own_index() {
        for (index, glyph) in GLYPH_STATIC_STR.iter().enumerate() {
            let mut chars = glyph.chars();
            let ch = chars.next().expect("a glyph is one character");
            assert!(chars.next().is_none(), "glyph {index} is more than one character");
            assert_eq!(find_glyph_index(ch), Some(index as u8), "glyph {glyph:?}");
        }
    }

    #[test]
    fn indices_above_127_are_not_wrapped() {
        assert_eq!(find_glyph_index('╰'), Some(230));
        assert_eq!(find_glyph_index(' '), Some(SPACE));
        assert_eq!(find_glyph_index('▀'), Some(HALF_UPPER_BLOCK));
    }

    #[test]
    fn a_character_outside_the_table_is_not_found() {
        assert_eq!(find_glyph_index('é'), None);
    }
}
