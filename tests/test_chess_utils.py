"""Tests for correcting misread moves. They need no key and no network."""
import json
from pathlib import Path

import chess
import groq
import httpx
import pytest

from app.services.groq_service import groq_service
from app.utils import chess_utils
from app.utils.chess_utils import validate_moves
from tests.test_extract import MOVES, upload

LONG = json.loads((Path(__file__).parent / "fixtures" / "long_reading.json").read_text())
# Morphy's "Opera Game", Paris 1858.
OPERA = ("e4 e5 Nf3 d6 d4 Bg4 dxe5 Bxf3 Qxf3 dxe5 Bc4 Nf6 Qb3 Qe7 Nc3 c6 Bg5 b5 Nxb5 cxb5 Bxb5+ Nbd7 O-O-O Rd8 "
         "Rxd7 Rxd7 Rd1 Qe6 Bxd7+ Nxd7 Qb8+ Nxb8 Rd8#").split()


def final_position(moves):
    board = chess.Board()
    for move in moves:
        board.push_san(move)
    return board.fen()


def misread(moves, changes):
    return [changes.get(i, move) for i, move in enumerate(moves)]


@pytest.mark.parametrize("game", [MOVES, OPERA, LONG["played"], ["f3", "e5", "g4", "Qh4#"], []])
def test_correct_reading_is_unchanged(game):
    assert validate_moves(game) == (game, final_position(game))


@pytest.mark.parametrize("changes", [
    {10: "Be4"},              # Not legal.
    {9: "de5"},               # Not standard notation.
    {13: "Qc7"},              # Legal, and wrong only because of the move 14 plies later.
    {22: "0-0-0"},            # Castling written with zeros.
    {5: "Bg9", 17: "65"},     # Two mistakes.
    {18: "???"},              # Unreadable, found from the moves around it.
])
def test_misread_move_does_not_damage_the_rest(changes):
    assert validate_moves(misread(OPERA, changes)) == (OPERA, final_position(OPERA))


def test_full_length_sheet():
    """A real reading of a crowded 60-row sheet, with 10 of 120 moves misread."""
    moves, fen = validate_moves(LONG["read"])

    assert [move.rstrip("+#") for move in moves] == LONG["played"]
    assert fen == final_position(LONG["played"])


def test_later_moves_decide_which_piece_moved():
    start = "Nf3 Nf6 d3 d6".split()
    for knight, other in (("Nbd2", "Ng5"), ("Nfd2", "Nc3")):
        assert validate_moves([*start, "Nd2", "e6", other])[0] == [*start, knight, "e6", other]


@pytest.mark.parametrize("read, played", [("a8Q", "a8=Q"), ("a8", "a8=Q"), ("bxa8=N", "bxa8=N"), ("ba8Q", "bxa8=Q")])
def test_promotion(read, played):
    start = "a4 b5 axb5 a6 bxa6 Bb7 axb7 Nc6".split()
    if played.startswith("a8"):
        start = "a4 b5 axb5 a6 bxa6 Nc6 a7 Rb8".split()

    assert validate_moves([*start, read])[0] == [*start, played]


def test_move_read_twice_is_shown_but_not_played():
    read = OPERA[:8] + [OPERA[7]] + OPERA[8:]

    assert validate_moves(read) == (read, final_position(OPERA))


def test_skipped_move_leaves_the_other_moves_alone():
    read = OPERA[:7] + OPERA[8:]

    moves, _ = validate_moves(read)

    assert len(moves) == len(read)
    assert moves[:7] == OPERA[:7]
    assert sum(a == b for a, b in zip(moves, read)) >= len(read) - 3


def test_rest_of_a_sheet_that_makes_no_sense_is_shown_as_read():
    nonsense = ["Kh8", "Qa1", "???", "Rh5", "Ka8", "12", "Qh1", "Kd4", "1-0"]

    moves, fen = validate_moves(MOVES + nonsense)

    assert moves == MOVES + nonsense
    assert fen == final_position(MOVES)


def test_blanks_and_move_numbers_are_skipped():
    assert validate_moves(["1.", "e4", "", " e5 ", "2.", "Nf3", "1-0"])[0] == ["e4", "e5", "Nf3", "1-0"]


def test_work_is_limited_on_a_hopeless_sheet(monkeypatch):
    examined = []
    named_moves = chess_utils.named_moves
    monkeypatch.setattr(chess_utils, "named_moves", lambda board: examined.append(1) or named_moves(board))
    read = [move[:-1] + "123456781"[int(move[-1])] if move[-1].isdigit() else move for move in LONG["played"]]

    moves, _ = validate_moves(read)

    assert len(moves) == len(read)
    assert len(examined) <= chess_utils.MAX_WORK


def test_reply_format(monkeypatch):
    """The reply has the same fields as before, with the reading itself in raw_text."""
    raw_text = json.dumps(misread(MOVES, {3: "Ne6"}))
    reply = {"id": "x", "object": "chat.completion", "created": 0, "model": "x", "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": raw_text}}]}
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=reply)))
    monkeypatch.setattr(groq_service, "client", groq.AsyncGroq(api_key="test", http_client=http_client))

    response = upload()

    assert response.status_code == 200, response.text
    assert response.json() == {
        "moves": MOVES, "fen": final_position(MOVES), "raw_text": raw_text, "parsed_text": " ".join(MOVES)}
