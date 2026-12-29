"""Pixel grids for the forest HUD. A dot is transparent."""

DIGIT_COLORS = {
    'K': '#07150d',
    'G': '#78f08d',
    'g': '#3ba85c',
    'd': '#236b3a',
    'L': '#c7fa9e',
    'M': '#ac9857',
    'm': '#80643e',
    'B': '#c89056',
    'b': '#8c5c30',
    'Y': '#f7dc6f',
    'O': '#f59d4e',
    'R': '#ff6e6e',
    'W': '#eef9dc',
    'C': '#7fe8ff',
}

# 用同一套色阶画十个数字。每行是九个像素的位掩码，最外层另加一圈暗色轮廓。
def _numeral(rows):
    cells = {(x+1, y+1) for y, row in enumerate(rows) for x, bit in enumerate(row) if bit == '#'}
    shades = 'LGGGGGggMm'
    def paint(x, y):
        if (x, y) in cells:
            return shades[y-1]
        if any((x+a, y+b) in cells for a,b in ((1,0),(-1,0),(0,1),(0,-1))):
            return 'K'
        return '.'
    return tuple(''.join(paint(x, y) for x in range(11)) for y in range(12))


DIGITS = {
    '0': _numeral((
        '..#####..', '.#######.', '###...###', '##.....##', '##.....##',
        '##.....##', '##.....##', '###...###', '.#######.', '..#####..',
    )),
    '1': _numeral((
        '...###...', '..####...', '.#####...', '...###...', '...###...',
        '...###...', '...###...', '...###...', '.#######.', '.#######.',
    )),
    '2': _numeral((
        '.#######.', '#########', '##.....##', '.......##', '.....###.',
        '...####..', '.####....', '###......', '#########', '#########',
    )),
    '3': _numeral((
        '########.', '#########', '.......##', '......###', '...#####.',
        '...#####.', '......###', '.......##', '#########', '########.',
    )),
    '4': _numeral((
        '.....###.', '....####.', '...##.##.', '..##..##.', '.##...##.',
        '##....##.', '#########', '#########', '......##.', '......##.',
    )),
    '5': _numeral((
        '#########', '#########', '##.......', '##.......', '########.',
        '#########', '.......##', '.......##', '#########', '########.',
    )),
    '6': _numeral((
        '..######.', '.#######.', '###......', '##.......', '########.',
        '#########', '##.....##', '###....##', '.########', '..######.',
    )),
    '7': _numeral((
        '#########', '#########', '.......##', '......###', '.....###.',
        '....###..', '...###...', '..###....', '..###....', '..###....',
    )),
    '8': _numeral((
        '.#######.', '#########', '##.....##', '##.....##', '.#######.',
        '.#######.', '##.....##', '##.....##', '#########', '.#######.',
    )),
    '9': _numeral((
        '.######..', '########.', '##....###', '##.....##', '#########',
        '.########', '.......##', '......###', '.#######.', '.######..',
    )),
    '.': ('.KK.', 'KLLK', 'KGCK', '.KK.'),
    '~': ('.........', '.KKK.....', 'KGGGK..KK', 'KG.KGGGK.', '....KKK..'),
}

FOX_CMAP = {'K': '#0b1a12', 'O': '#f28e43', 'o': '#c96228', 'W': '#f8f4e4', 'G': '#74e08a'}

FOX_UP = (
    '.........KK.KK.',
    '........KOOOKOK',
    '....KK..KOOOOOK',
    '..KWWKK.KOOWKOK',
    '.KWWOOOKOOOOOK.',
    'KWWOOOOOOOOWK..',
    '.KKKOOOOOOOK...',
    '....KOOOKOK....',
    '...KOOK..KOK...',
    '...KKK....KK...',
)

FOX_RUN = (
    '..........KK.KK',
    '.........KOOOKK',
    '.KKK.....KOOOOK',
    'KWWOKKKK.KOOWKK',
    'KWWOOOOOOOOOOK.',
    '.KKOOOOOOOOOWK.',
    '...KOOOKKOOOK..',
    '..KOOK....KOOK.',
    '..KKK......KKK.',
)

FOX_DOWN = (
    '........KK.KK..',
    '.......KOOOKK..',
    '.KK....KOOOOOK.',
    'KWWOKK.KOOWKOK.',
    '.KWWOOOOOOOOOK.',
    '..KKOOOOOOOWK..',
    '....KOOOKKOOOK.',
    '.....KOOK..KOK.',
    '.....KKK....KK.',
)

SQ_CMAP = {
    'K': '#0b1a12',
    'B': '#c67d43',
    'b': '#8f5327',
    'W': '#f4ecd8',
    'Y': '#f5ca70',
    'G': '#74e08a',
    'C': '#7dd3fc',
    'R': '#ff7d74',
}

SQ_RUN = (
    '.KKK....KK..',
    'KBBBK..KBBK.',
    'KBWBBK.KBWKK',
    'KBBBBKKBBBBK',
    '.KBBBBBBBBYK',
    '..KBBBBBBYYK',
    '...KBBKKBBK.',
    '..KBBK..KBBK',
)

SQ_SIT = (
    '.KKK...KK...',
    'KBBBK.KBBK..',
    'KBWBBKKBWKK.',
    'KBBBBKBBBBK.',
    '.KBBBBBBYYYK',
    '..KBBBBBYYYK',
    '..KBBBBBBYYK',
    '..KKKKKKKK..',
)

SQ_KO = ('..KKKKKKKK..', '.KBBBBBBBBK.', 'KBBWWBBBBBBK', 'KBWBBKBBBBBK', '.KKK..KBBKK.', '.....KBBK...')

MUSHROOM_BODY = (
    '....KKKKKK....',
    '..KKCCCCCCKK..',
    '.KCCWWCCWWCCK.',
    'KCCCCCCCCCCCCK',
    'KCCCWWCCCCWWCK',
    'KCCCCCCCCCCCCK',
    '.KKKKKKKKKKKK.',
    '...KWWWWWWK...',
    '...KWWWWWWK...',
    '...KWWWWWWK...',
    '...KWWWWWWK...',
    '....KKKKKK....',
)

PETAL_CMAP = {
    'P': '#ffb8d0',
    'p': '#e685a8',
    'W': '#f6ffe8',
    'w': '#cde8c5',
    'Y': '#ffe880',
    'y': '#d9b64c',
    'G': '#7ef290',
    'g': '#3ca85e',
    'L': '#c9ff9e',
    'C': '#84f7c8',
    'K': '#08170e',
}

PETAL_A = ('PP.', '.Pp')

PETAL_B = ('.P', 'Pp', '.p')

BLOSSOM = ('.W.', 'WYW', '.W.')

YELLOW_PETAL = ('YY.', '.Yy')

LEAF_A = ('.GG.', 'gGGL', '..g.')

LEAF_B = ('.G', 'gL', 'Gg', '.g')

ICONS = {
    'theme': (
        {'K': '#0b1a12', 'G': '#74e08a', 'g': '#2f6b47', 'Y': '#f5ca70'},
        (
            '......KKK...',
            '....KKGGYK..',
            '...KGGgYYK..',
            '..KGGggYYK..',
            '.KGGggYYY...',
            '.KGggYYY....',
            'KGGgYYK.....',
            'KGgYYK......',
            '.KggK.......',
            '..KK........',
        ),
    ),
    'settings': (
        {'K': '#0b1a12', 'B': '#c68b53', 'b': '#7a4e28', 'Y': '#f5ca70', 'G': '#74e08a'},
        (
            '....KGGK....',
            '...KBBBBK...',
            '..KBbYbBBK..',
            '.KBBbBBbBBK.',
            '.KBbYBBYbBK.',
            '.KBBbBBbBBK.',
            '..KBbYbBBK..',
            '...KBBbBK...',
            '....KBBK....',
            '.....KK.....',
        ),
    ),
    'close': (
        {'K': '#0b1a12', 'B': '#b8895c', 'G': '#74e08a'},
        (
            '.G......GG..',
            '.KB....BK...',
            '..KB..BK....',
            '...KBBK.....',
            '....BB......',
            '...KBBK.....',
            '..KB..BK....',
            '.KB....BKG..',
            '.K......KK..',
        ),
    ),
    'guard': (
        {'K': '#0b1a12', 'B': '#b8834f', 'Y': '#f5ca70', 'G': '#74e08a'},
        (
            '....KKKK....',
            '..KKYYYYKK..',
            '.KYBBBBBBYK.',
            '.KYBGGGGYBK.',
            '.KYBGGGGYBK.',
            '..KYBGGYBK..',
            '...KYBBYK...',
            '....KYYK....',
            '.....KK.....',
        ),
    ),
    'lock': (
        {'K': '#0b1a12', 'Y': '#f5ca70', 'B': '#9e6b40', 'G': '#74e08a'},
        (
            '...KKKK.....',
            '..KYYYYK....',
            '..KY..YK....',
            '.KKKKKKKK...',
            '.KBBBBBBK...',
            '.KBBGGBBK...',
            '.KBBBBBBK...',
            '.KGGKKGGK...',
            '..KKKKKK....',
        ),
    ),
    'update': (
        {'K': '#0b1a12', 'T': '#d8b480', 'W': '#f4f6e2', 'Y': '#f5ca70', 'R': '#ff6b6b'},
        (
            '..K....K....',
            '.KTTKKTTK...',
            '.KTWKWTKK...',
            '..KTYTTK....',
            '.KTTTTTTK...',
            '..KWWWWK....',
            '..KWWRWK....',
            '..KWWWWK....',
            '...KKKK.....',
        ),
    ),
    'tool': (
        {'K': '#0b1a12', 'S': '#d4e4dc', 's': '#8aa698', 'B': '#b8834f', 'G': '#74e08a'},
        (
            '....KKKK....',
            '...KSSSSK...',
            '..KSSssBK...',
            '..KSSKBBK...',
            '...KK.KBK...',
            '......KBK...',
            '.....KBBK...',
            '....KBBKG...',
            '....KKKK....',
        ),
    ),
    'status': (
        {'g': '#52a866', 'Y': '#f5e684', 'W': '#ffffff'},
        ('...gggg...', '..gYYYYg..', '.gYYWWYYg.', '.gYYWWYYg.', '..gYYYYg..', '...gggg...'),
    ),
    'cost': (
        {'K': '#0b1a12', 'b': '#8f592c', 'Y': '#f5ca70', 'W': '#fff7cc'},
        ('...KK....', '.KKbbKK..', 'KbbbbbbK.', 'KYYWWYYK.', 'KYYYYYYK.', '.KYYYYK..', '..KKKK...'),
    ),
    'ant': (
        {'K': '#0b1a12', 'G': '#74e08a', 'g': '#3d995c', 'A': '#d2e5c0'},
        (
            '...KKKKKK...',
            '..KGGGGGGK..',
            '.KGGgGGGGGK.',
            '..KGGGGGGK..',
            '...KK..KK...',
            '.AA..AA..AA.',
            'AAAA.AA.AAA.',
            '.A..A..A..A.',
            'A...A..A...A',
        ),
    ),
}
