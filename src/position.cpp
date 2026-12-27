/**
 * @file position.cpp
 * @brief FEN parsing and printing, attack queries, and making and unmaking moves.
 */

#include "position.hpp"

#include <cstdio>
#include <string_view>

#include "eval/weights.hpp"
#include "text.hpp"
#include "zobrist.hpp"

namespace ce
{

namespace
{

// Rights surviving a move that touches each square, as an AND mask.
constexpr std::array<int, SQUARE_NB> CASTLING_MASK = []
{
    std::array<int, SQUARE_NB> mask{};
    mask.fill(ANY_CASTLING);
    mask[E1] &= ~(WHITE_OO | WHITE_OOO);
    mask[E8] &= ~(BLACK_OO | BLACK_OOO);
    mask[H1] &= ~WHITE_OO;
    mask[A1] &= ~WHITE_OOO;
    mask[H8] &= ~BLACK_OO;
    mask[A8] &= ~BLACK_OOO;
    return mask;
}();

std::string quoted(const std::string& text) { return "'" + text + "'"; }

int castling_rights_from_string(const std::string& text)
{
    if (text == "-")
    {
        return 0;
    }
    int rights = 0;
    for (const char c : text)
    {
        const auto index = std::string_view("KQkq").find(c);
        if (index == std::string_view::npos)
        {
            throw FenError("invalid castling rights " + quoted(text));
        }
        rights |= 1 << index;
    }
    return rights;
}

Square square_from_name(const std::string& name)
{
    if (name == "-")
    {
        return NO_SQUARE;
    }
    if (name.size() != 2 || name[0] < 'a' || name[0] > 'h' || name[1] < '1' || name[1] > '8')
    {
        throw FenError("invalid square name " + quoted(name));
    }
    return make_square(name[0] - 'a', name[1] - '1');
}

std::int64_t move_counter(const std::string& text)
{
    // The cap only rules out nonsense that could overflow as the game goes on.
    constexpr std::int64_t MAX_COUNTER = 1'000'000;
    const auto value = ce::text::parse_int(text);
    if (!value || *value < 0 || *value > MAX_COUNTER)
    {
        throw FenError("invalid move counter " + quoted(text));
    }
    return *value;
}

}  // namespace

std::string castling_rights_to_string(int rights)
{
    if (rights == 0)
    {
        return "-";
    }
    std::string text;
    for (int i = 0; i < 4; ++i)
    {
        if (rights & (1 << i))
        {
            text += "KQkq"[i];
        }
    }
    return text;
}

void Position::clear()
{
    for (auto& side : pieces_)
    {
        side.fill(0);
    }
    occupied_.fill(0);
    occupied_all_ = 0;
    board_.fill(NO_PIECE);
    side_to_move_ = WHITE;
    castling_rights_ = 0;
    ep_square_ = NO_SQUARE;
    halfmove_clock_ = 0;
    fullmove_number_ = 1;
    key_ = 0;
    pawn_key_ = 0;
    placement_ = {};
    phase_ = 0;
    history_.clear();
}

void Position::toggle_piece(Piece piece, Bitboard squares)
{
    const Color color = color_of(piece);
    pieces_[color][type_of(piece)] ^= squares;
    occupied_[color] ^= squares;
    occupied_all_ ^= squares;
}

void Position::unmove_piece(Square origin, Square target)
{
    const Piece piece = board_[target];
    toggle_piece(piece, square_bb(origin) | square_bb(target));
    board_[target] = NO_PIECE;
    board_[origin] = piece;
}

void Position::put_piece(Piece piece, Square square)
{
    toggle_piece(piece, square_bb(square));
    board_[square] = piece;
    const Key key = zobrist::PIECE_SQUARE[piece][square];
    key_ ^= key;
    if (type_of(piece) == PAWN)
    {
        pawn_key_ ^= key;
    }
    placement_ += weights::PLACEMENT[piece][square];
    phase_ += weights::PHASE_WEIGHT[type_of(piece)];
}

void Position::remove_piece(Square square)
{
    const Piece piece = board_[square];
    toggle_piece(piece, square_bb(square));
    board_[square] = NO_PIECE;
    const Key key = zobrist::PIECE_SQUARE[piece][square];
    key_ ^= key;
    if (type_of(piece) == PAWN)
    {
        pawn_key_ ^= key;
    }
    placement_ -= weights::PLACEMENT[piece][square];
    phase_ -= weights::PHASE_WEIGHT[type_of(piece)];
}

void Position::move_piece(Square origin, Square target)
{
    const Piece piece = board_[origin];
    toggle_piece(piece, square_bb(origin) | square_bb(target));
    board_[origin] = NO_PIECE;
    board_[target] = piece;
    const Key key = zobrist::PIECE_SQUARE[piece][origin] ^ zobrist::PIECE_SQUARE[piece][target];
    key_ ^= key;
    if (type_of(piece) == PAWN)
    {
        pawn_key_ ^= key;
    }
    placement_ += weights::PLACEMENT[piece][target] - weights::PLACEMENT[piece][origin];
}

Bitboard Position::attackers_to(Square square, Bitboard occupied) const
{
    const auto& white = pieces_[WHITE];
    const auto& black = pieces_[BLACK];
    const Bitboard queens = white[QUEEN] | black[QUEEN];
    return (TABLES.pawn[WHITE][square] & black[PAWN]) | (TABLES.pawn[BLACK][square] & white[PAWN]) |
           (TABLES.knight[square] & (white[KNIGHT] | black[KNIGHT])) |
           (TABLES.king[square] & (white[KING] | black[KING])) |
           (bishop_attacks(square, occupied) & (white[BISHOP] | black[BISHOP] | queens)) |
           (rook_attacks(square, occupied) & (white[ROOK] | black[ROOK] | queens));
}

bool Position::is_attacked_by(Square square, Color color) const
{
    const auto& their = pieces_[color];
    if (TABLES.pawn[color ^ 1][square] & their[PAWN])
    {
        return true;
    }
    if (TABLES.knight[square] & their[KNIGHT])
    {
        return true;
    }
    if (TABLES.king[square] & their[KING])
    {
        return true;
    }
    const Bitboard queens = their[QUEEN];
    if (bishop_attacks(square, occupied_all_) & (their[BISHOP] | queens))
    {
        return true;
    }
    return (rook_attacks(square, occupied_all_) & (their[ROOK] | queens)) != 0;
}

bool Position::en_passant_is_legal(Square ep, Square victim) const
{
    const Color us = side_to_move_;
    const Color them = us ^ 1;
    Bitboard candidates = TABLES.pawn[them][ep] & pieces_[us][PAWN];
    if (!candidates)
    {
        return false;
    }

    const Square king = king_square(us);
    const auto& their = pieces_[them];
    const Bitboard ep_bb = square_bb(ep);
    const Bitboard victim_bb = square_bb(victim);

    while (candidates)
    {
        const Bitboard capturer_bb = square_bb(pop_lsb(candidates));
        const Bitboard occupied = (occupied_all_ ^ capturer_bb ^ victim_bb) | ep_bb;
        if (bishop_attacks(king, occupied) & (their[BISHOP] | their[QUEEN]))
        {
            continue;
        }
        if (rook_attacks(king, occupied) & (their[ROOK] | their[QUEEN]))
        {
            continue;
        }
        if (TABLES.knight[king] & their[KNIGHT])
        {
            continue;
        }
        // The captured pawn is gone, so it cannot be the checker.
        if (TABLES.pawn[us][king] & (their[PAWN] ^ victim_bb))
        {
            continue;
        }
        if (TABLES.king[king] & their[KING])
        {
            continue;
        }
        return true;
    }
    return false;
}

void Position::make_move(Move move)
{
    const Square origin = move_origin(move);
    const Square target = move_target(move);
    const MoveFlags flags = move_flags(move);
    const Color us = side_to_move_;
    const Piece moving = board_[origin];

    Piece captured = NO_PIECE;
    Square captured_square = NO_SQUARE;
    if (flags == EP_CAPTURE)
    {
        captured_square = target - pawn_push(us);
        captured = board_[captured_square];
    }
    else if (flags & CAPTURE_BIT)
    {
        captured_square = target;
        captured = board_[target];
    }

    history_.push_back({move, captured, castling_rights_, ep_square_, halfmove_clock_, key_,
                        pawn_key_, placement_, phase_});

    if (ep_square_ != NO_SQUARE)
    {
        key_ ^= zobrist::EN_PASSANT[file_of(ep_square_)];
        ep_square_ = NO_SQUARE;
    }

    if (captured != NO_PIECE)
    {
        remove_piece(captured_square);
    }

    move_piece(origin, target);
    if (flags & PROMOTION_BIT)
    {
        remove_piece(target);
        put_piece(make_piece(us, KNIGHT + (flags & PROMOTION_PIECE_MASK)), target);
    }
    else if (flags == KING_CASTLE)
    {
        move_piece(target + 1, target - 1);
    }
    else if (flags == QUEEN_CASTLE)
    {
        move_piece(target - 2, target + 1);
    }

    const int rights = castling_rights_ & CASTLING_MASK[origin] & CASTLING_MASK[target];
    if (rights != castling_rights_)
    {
        key_ ^= zobrist::CASTLING[castling_rights_] ^ zobrist::CASTLING[rights];
        castling_rights_ = rights;
    }

    if (captured != NO_PIECE || type_of(moving) == PAWN)
    {
        halfmove_clock_ = 0;
    }
    else
    {
        ++halfmove_clock_;
    }

    if (us == BLACK)
    {
        ++fullmove_number_;
    }

    side_to_move_ = us ^ 1;
    key_ ^= zobrist::SIDE_TO_MOVE;

    // Checked after the side flip, since legality is judged for the capturing side.
    if (flags == DOUBLE_PUSH)
    {
        const Square ep = (origin + target) >> 1;
        if (en_passant_is_legal(ep, target))
        {
            ep_square_ = ep;
            key_ ^= zobrist::EN_PASSANT[file_of(ep)];
        }
    }
}

void Position::unmake_move()
{
    const UndoInfo undo = history_.back();
    history_.pop_back();
    const Move move = undo.move;
    const Square origin = move_origin(move);
    const Square target = move_target(move);
    const MoveFlags flags = move_flags(move);

    const Color us = side_to_move_ ^ 1;
    side_to_move_ = us;
    if (us == BLACK)
    {
        --fullmove_number_;
    }

    if (flags & PROMOTION_BIT)
    {
        const Piece pawn = make_piece(us, PAWN);
        toggle_piece(board_[target], square_bb(target));
        toggle_piece(pawn, square_bb(target));
        board_[target] = pawn;
    }
    else if (flags == KING_CASTLE)
    {
        unmove_piece(target + 1, target - 1);
    }
    else if (flags == QUEEN_CASTLE)
    {
        unmove_piece(target - 2, target + 1);
    }

    unmove_piece(origin, target);

    if (undo.captured != NO_PIECE)
    {
        const Square square = flags == EP_CAPTURE ? target - pawn_push(us) : target;
        toggle_piece(undo.captured, square_bb(square));
        board_[square] = undo.captured;
    }

    castling_rights_ = undo.castling_rights;
    ep_square_ = undo.ep_square;
    halfmove_clock_ = undo.halfmove_clock;
    key_ = undo.key;
    pawn_key_ = undo.pawn_key;
    placement_ = undo.placement;
    phase_ = undo.phase;
}

void Position::make_null_move()
{
    history_.push_back({MOVE_NONE, NO_PIECE, castling_rights_, ep_square_, halfmove_clock_, key_,
                        pawn_key_, placement_, phase_});
    if (ep_square_ != NO_SQUARE)
    {
        key_ ^= zobrist::EN_PASSANT[file_of(ep_square_)];
        ep_square_ = NO_SQUARE;
    }
    ++halfmove_clock_;
    if (side_to_move_ == BLACK)
    {
        ++fullmove_number_;
    }
    side_to_move_ ^= 1;
    key_ ^= zobrist::SIDE_TO_MOVE;
}

void Position::unmake_null_move()
{
    const UndoInfo undo = history_.back();
    history_.pop_back();
    side_to_move_ ^= 1;
    if (side_to_move_ == BLACK)
    {
        --fullmove_number_;
    }
    castling_rights_ = undo.castling_rights;
    ep_square_ = undo.ep_square;
    halfmove_clock_ = undo.halfmove_clock;
    key_ = undo.key;
    pawn_key_ = undo.pawn_key;
}

std::pair<Key, Key> Position::compute_keys() const
{
    Key key = 0;
    Key pawn_key = 0;
    for (Square square = 0; square < SQUARE_NB; ++square)
    {
        const Piece piece = board_[square];
        if (piece == NO_PIECE)
        {
            continue;
        }
        const Key piece_key = zobrist::PIECE_SQUARE[piece][square];
        key ^= piece_key;
        if (type_of(piece) == PAWN)
        {
            pawn_key ^= piece_key;
        }
    }
    key ^= zobrist::CASTLING[castling_rights_];
    if (ep_square_ != NO_SQUARE)
    {
        key ^= zobrist::EN_PASSANT[file_of(ep_square_)];
    }
    if (side_to_move_ == BLACK)
    {
        key ^= zobrist::SIDE_TO_MOVE;
    }
    return {key, pawn_key};
}

void Position::parse_placement(const std::string& placement, const std::string& fen)
{
    int rank = LAST_RANK;
    int file = 0;
    for (const char c : placement)
    {
        if (c == '/')
        {
            if (file != FILE_NB)
            {
                throw FenError("FEN rank " + std::to_string(rank + 1) +
                               " does not cover 8 files: " + quoted(fen));
            }
            --rank;
            file = 0;
            if (rank < 0)
            {
                throw FenError("FEN has too many ranks: " + quoted(fen));
            }
        }
        else if (c >= '0' && c <= '9')
        {
            file += c - '0';
        }
        else
        {
            const auto index = PIECE_TO_CHAR.find(c);
            if (index == std::string_view::npos || static_cast<int>(index) >= NO_PIECE)
            {
                throw FenError("invalid piece " + quoted(std::string(1, c)) +
                               " in FEN: " + quoted(fen));
            }
            if (file >= FILE_NB)
            {
                throw FenError("FEN rank " + std::to_string(rank + 1) +
                               " overflows: " + quoted(fen));
            }
            put_piece(static_cast<Piece>(index), make_square(file, rank));
            ++file;
        }
    }
    if (rank != 0 || file != FILE_NB)
    {
        throw FenError("FEN placement does not describe 64 squares: " + quoted(fen));
    }
}

void Position::set_fen(const std::string& fen)
{
    const auto fields = text::split(fen);
    if (fields.size() < 4)
    {
        throw FenError("FEN needs at least 4 fields, got " + std::to_string(fields.size()) + ": " +
                       quoted(fen));
    }

    clear();
    parse_placement(fields[0], fen);

    const std::string& active = fields[1];
    if (active != "w" && active != "b")
    {
        throw FenError("invalid side to move " + quoted(active) + " in FEN: " + quoted(fen));
    }
    side_to_move_ = active == "w" ? WHITE : BLACK;

    castling_rights_ = castling_rights_from_string(fields[2]) & ANY_CASTLING;
    // Keep a right only when its king and rook stand on their home squares: move
    // generation and make_move assume both are there. Done before the key is computed.
    struct HomeSquares
    {
        int right;
        Color color;
        Square king;
        Square rook;
    };
    static constexpr HomeSquares HOMES[] = {
        {WHITE_OO, WHITE, E1, H1},
        {WHITE_OOO, WHITE, E1, A1},
        {BLACK_OO, BLACK, E8, H8},
        {BLACK_OOO, BLACK, E8, A8},
    };
    for (const auto& home : HOMES)
    {
        if (board_[home.king] != make_piece(home.color, KING) ||
            board_[home.rook] != make_piece(home.color, ROOK))
        {
            castling_rights_ &= ~home.right;
        }
    }
    ep_square_ = square_from_name(fields[3]);

    for (Color color : {WHITE, BLACK})
    {
        if (popcount(pieces_[color][KING]) != 1)
        {
            throw FenError("FEN must have exactly one king per side: " + quoted(fen));
        }
    }
    // A position where the side that just moved is still in check is unreachable, and
    // would let move generation capture a king.
    if (left_king_in_check())
    {
        throw FenError("side not to move is left in check: " + quoted(fen));
    }

    if (ep_square_ != NO_SQUARE)
    {
        // The pawn to capture has just moved two squares, passing over the en passant square.
        constexpr int EP_RANK = 5;  // from the capturing side
        const Color us = side_to_move_;
        const Square victim = ep_square_ - pawn_push(us);
        const bool follows_double_push = relative_rank(us, ep_square_) == EP_RANK &&
                                         board_[victim] == make_piece(us ^ 1, PAWN) &&
                                         board_[ep_square_] == NO_PIECE &&
                                         board_[ep_square_ + pawn_push(us)] == NO_PIECE;
        if (!follows_double_push || !en_passant_is_legal(ep_square_, victim))
        {
            ep_square_ = NO_SQUARE;
        }
    }

    halfmove_clock_ = fields.size() > 4 ? move_counter(fields[4]) : 0;
    fullmove_number_ = fields.size() > 5 ? move_counter(fields[5]) : 1;

    key_ ^= zobrist::CASTLING[castling_rights_];
    if (ep_square_ != NO_SQUARE)
    {
        key_ ^= zobrist::EN_PASSANT[file_of(ep_square_)];
    }
    if (side_to_move_ == BLACK)
    {
        key_ ^= zobrist::SIDE_TO_MOVE;
    }
}

std::string Position::fen() const
{
    std::string placement;
    for (int rank = LAST_RANK; rank >= 0; --rank)
    {
        int empty = 0;
        for (int file = 0; file < FILE_NB; ++file)
        {
            const Piece piece = board_[make_square(file, rank)];
            if (piece == NO_PIECE)
            {
                ++empty;
                continue;
            }
            if (empty)
            {
                placement += std::to_string(empty);
                empty = 0;
            }
            placement += PIECE_TO_CHAR[piece];
        }
        if (empty)
        {
            placement += std::to_string(empty);
        }
        if (rank)
        {
            placement += '/';
        }
    }
    return placement + (side_to_move_ == WHITE ? " w " : " b ") +
           castling_rights_to_string(castling_rights_) + ' ' + square_name(ep_square_) + ' ' +
           std::to_string(halfmove_clock_) + ' ' + std::to_string(fullmove_number_);
}

std::string Position::to_string() const
{
    std::string out;
    for (int rank = LAST_RANK; rank >= 0; --rank)
    {
        out += std::to_string(rank + 1);
        for (int file = 0; file < FILE_NB; ++file)
        {
            out += ' ';
            out += PIECE_TO_CHAR[board_[make_square(file, rank)]];
        }
        out += '\n';
    }
    out += "  a b c d e f g h\n\nfen: " + fen() + "\nkey: ";
    char buffer[17];
    std::snprintf(buffer, sizeof buffer, "%016llx", static_cast<unsigned long long>(key_));
    return out + buffer;
}

}  // namespace ce
