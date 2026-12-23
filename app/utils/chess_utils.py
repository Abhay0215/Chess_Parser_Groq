import heapq
import re
from functools import lru_cache
from itertools import combinations, count

import chess

# What each explanation of a move on the sheet costs. The game with the lowest total wins.
WRONG_CHARACTER = 1.0
LOOK_ALIKE = 0.7        # Characters that are easily confused in handwriting.
MISSING_MARK = 0.3      # Players often leave these out: x, = and -.
UNREADABLE = 2.0        # Any legal move, however different from what was read.
NOT_PLAYED = 1.5        # The text is not a move in this game, for example a move read twice.
REST_NOT_PLAYED = 0.3   # Each further move when the rest of the sheet makes no sense.

PROGRESS = 0.1          # Head start per move, so longer partial games are tried first.
MAX_GAMES_PER_MOVE = 60  # Partial games kept at each point in the sheet.
MAX_WORK = 1500         # Positions to examine, about one second. After that, the best game so far is used.
SECOND_LOOK = 100       # Positions to examine for a closer game once the first complete one is found.

LOOK_ALIKES = {
    frozenset(pair)
    for group in ("b6h", "b8", "ce0", "ado0", "17", "358", "49", "g9q", "ft", "B8R", "NHK")
    for pair in combinations(group, 2)
}


def _missing(character):
    return MISSING_MARK if character in "x=-" else WRONG_CHARACTER


def _swapped(a, b):
    if a == b:
        return 0
    return LOOK_ALIKE if frozenset((a, b)) in LOOK_ALIKES else WRONG_CHARACTER


@lru_cache(maxsize=20000)
def spelling_cost(read, name):
    """How unlikely it is that the move `name` was read as `read`: a weighted edit distance."""
    if len(read) > 10:
        return UNREADABLE
    if re.fullmatch("[a-h][a-h]", read) and name.startswith(f"{read[0]}x{read[1]}"):
        return MISSING_MARK  # Pawn captures are often written without the rank: "ed" for "exd5".
    if len(read) > 2 and read == name[0] + name[2:]:
        return MISSING_MARK  # So is which piece moved: "Rxf1" for "Rfxf1".
    row = [0]
    for b in name:
        row.append(row[-1] + _missing(b))
    for a in read:
        above, row = row, [row[0] + _missing(a)]
        for i, b in enumerate(name):
            row.append(min(above[i] + _swapped(a, b), above[i + 1] + _missing(a), row[i] + _missing(b)))
    return min(row[-1], UNREADABLE)


def named_moves(board):
    """Every legal move with its name, without + or #. Much faster than calling board.san() for each."""
    rivals = {}
    for move in board.legal_moves:
        rivals.setdefault((board.piece_type_at(move.from_square), move.to_square), []).append(move)

    for (piece, to), moves in rivals.items():
        target = ("x" if board.piece_type_at(to) else "") + chess.SQUARE_NAMES[to]
        for move in moves:
            file, rank = chess.SQUARE_NAMES[move.from_square]
            if piece == chess.PAWN:
                name = chess.SQUARE_NAMES[to]
                if file != name[0]:
                    name = f"{file}x{name}"
                if move.promotion:
                    name += "=" + chess.piece_symbol(move.promotion).upper()
            elif board.is_castling(move):
                name = "O-O" if to > move.from_square else "O-O-O"
            else:
                others = [chess.SQUARE_NAMES[other.from_square] for other in moves if other != move]
                same_file = any(other[0] == file for other in others)
                same_rank = any(other[1] == rank for other in others)
                origin = (file if others and (same_rank or not same_file) else "") + (rank if same_file else "")
                name = chess.piece_symbol(piece).upper() + origin + target
            yield move, name


def _move_as_read(board, text):
    try:
        return board.parse_san(text) or None  # "--" is a null move, which nobody plays.
    except ValueError:
        return None


def _position(board):
    return (board.pawns, board.knights, board.bishops, board.rooks, board.queens, board.kings,
            board.occupied_co[chess.WHITE], board.turn, board.castling_rights, board.ep_square)


def closest_game(texts):
    """
    Finds the legal game closest to everything that was read.
    Returns one entry per text: the move played, or None if the text was not played.

    Partial games wait in a queue, cheapest first. While moves are legal as read, only one game is
    followed. When it gets stuck, cheaper explanations come up, including a different earlier move.
    The first complete game is not always the closest, so the search goes on for a little while.
    """
    end = len(texts)
    # Compare without move numbers, quotes and marks such as + and !
    cleaned = [re.sub(r"^\d+\.+|[^\w=-]", "", text) for text in texts]
    order = count()  # Settles ties, so the queue never compares boards.
    queue = []
    seen = set()
    games_at = [0] * end
    work = 0
    limit = MAX_WORK
    best_cost, best = float("inf"), None

    def add(cost, index, board, move, played, as_read=None):
        heapq.heappush(queue, (cost - PROGRESS * index, -index, next(order), cost, board, move, played, as_read))

    add(0, 0, chess.Board(), None, None)
    while queue:
        _, index, _, cost, board, move, played, as_read = heapq.heappop(queue)
        index = -index
        if cost >= best_cost:
            continue
        if index == end:
            if best is None:
                limit = min(MAX_WORK, work + SECOND_LOOK)
            best_cost, best = cost, played
            continue
        if work >= limit:
            continue  # Out of time: only games that already have an ending still count.

        if as_read is None:
            if games_at[index] >= MAX_GAMES_PER_MOVE:
                continue
            if move:
                board = board.copy(stack=False)
                board.push(move)
            position = (index, _position(board))
            if position in seen:
                continue
            seen.add(position)
            games_at[index] += 1

            # The game may also end here, with the rest of the sheet left as it was read.
            left = end - index
            add(cost + NOT_PLAYED + REST_NOT_PLAYED * (left - 1), end, None, None, (played, None, left))

            as_read = _move_as_read(board, texts[index])
            if as_read:
                add(cost, index + 1, board, as_read, (played, as_read, 1))
                # Come back for the other moves only if nothing cheaper works out.
                add(cost + MISSING_MARK, index, board, None, played, as_read)
                continue

        work += 1
        for move, name in named_moves(board):
            if move != as_read:
                changed = max(spelling_cost(cleaned[index], name), MISSING_MARK)
                add(cost + changed, index + 1, board, move, (played, move, 1))
        add(cost + NOT_PLAYED, index + 1, board, None, (played, None, 1))

    game = []
    while best:
        best, move, times = best
        game += [move] * times
    return game[::-1]


def validate_moves(moves):
    """
    Corrects a list of moves read from a scoresheet and returns them with the final position (FEN).
    Text that does not fit the game is returned as it was read, but not played.
    """
    texts = [str(move).strip() for move in moves]
    # Skip blanks and move numbers that leaked through (e.g. "1."), and normalize castling (0-0 -> O-O).
    texts = [text.replace("0-0-0", "O-O-O").replace("0-0", "O-O") for text in texts if text and not text.endswith(".")]

    board = chess.Board()
    processed_moves = []
    for text, move in zip(texts, closest_game(texts)):
        if move:
            name = board.san(move)
            if text.rstrip("+#") != name.rstrip("+#"):
                text = name
            board.push(move)
        processed_moves.append(text)

    return processed_moves, board.fen()
