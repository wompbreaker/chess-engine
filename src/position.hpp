/**
 * @file position.hpp
 * @brief The board: bitboards plus a redundant piece-on-square array.
 */
#pragma once

#include <array>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "bitboard.hpp"
#include "move.hpp"
#include "score.hpp"
#include "types.hpp"

namespace ce
{

// Raised for a malformed or impossible FEN, and for illegal moves in move_from_uci.
struct FenError : std::invalid_argument
{
    using std::invalid_argument::invalid_argument;
};

struct UndoInfo
{
    Move move;
    Piece captured;
    int castling_rights;
    Square ep_square;
    std::int64_t halfmove_clock;
    Key key;
    Key pawn_key;
    Score placement;
    int phase;
};

class Position
{
public:
    Position() { set_fen(STARTING_FEN); }
    explicit Position(const std::string& fen) { set_fen(fen); }

    void set_fen(const std::string& fen);
    std::string fen() const;
    std::string to_string() const;  // the board, FEN and key

    Piece piece_on(Square square) const { return board_[square]; }
    Bitboard pieces(Color color, PieceType type) const { return pieces_[color][type]; }
    Bitboard occupied(Color color) const { return occupied_[color]; }
    Bitboard occupied_all() const { return occupied_all_; }
    Color side_to_move() const { return side_to_move_; }
    int castling_rights() const { return castling_rights_; }
    Square ep_square() const { return ep_square_; }
    std::int64_t halfmove_clock() const { return halfmove_clock_; }
    std::int64_t fullmove_number() const { return fullmove_number_; }
    Key key() const { return key_; }
    Key pawn_key() const { return pawn_key_; }
    // Material and piece-square total of the evaluation, White minus Black.
    Score placement() const { return placement_; }
    // Phase weight of all pieces. More than weights::TOTAL_PHASE after some promotions.
    int phase() const { return phase_; }
    const std::vector<UndoInfo>& history() const { return history_; }

    Square king_square(Color color) const { return lsb(pieces_[color][KING]); }

    Bitboard attackers_to(Square square, Bitboard occupied) const;
    bool is_attacked_by(Square square, Color color) const;
    bool in_check() const { return is_attacked_by(king_square(side_to_move_), side_to_move_ ^ 1); }

    // After make_move: the side that just moved left its king attacked, so the move was illegal.
    bool left_king_in_check() const
    {
        return is_attacked_by(king_square(side_to_move_ ^ 1), side_to_move_);
    }

    void make_move(Move move);
    void unmake_move();
    void make_null_move();
    void unmake_null_move();

    // Recomputed from scratch, to verify the incremental keys.
    std::pair<Key, Key> compute_keys() const;

private:
    void clear();
    void put_piece(Piece piece, Square square);
    void remove_piece(Square square);
    void move_piece(Square origin, Square target);
    // Only the bitboards and the board array, for unmake_move: it restores the rest from the
    // undo stack.
    void toggle_piece(Piece piece, Bitboard squares);
    void unmove_piece(Square origin, Square target);
    bool en_passant_is_legal(Square ep, Square victim) const;
    void parse_placement(const std::string& placement, const std::string& fen);

    std::array<std::array<Bitboard, PIECE_TYPE_NB>, COLOR_NB> pieces_{};
    std::array<Bitboard, COLOR_NB> occupied_{};
    Bitboard occupied_all_ = 0;
    std::array<Piece, SQUARE_NB> board_{};
    Color side_to_move_ = WHITE;
    int castling_rights_ = 0;
    Square ep_square_ = NO_SQUARE;
    std::int64_t halfmove_clock_ = 0;
    std::int64_t fullmove_number_ = 1;
    Key key_ = 0;
    Key pawn_key_ = 0;
    Score placement_;
    int phase_ = 0;
    std::vector<UndoInfo> history_;
};

// The castling field of a FEN, e.g. KQkq; - for no rights.
std::string castling_rights_to_string(int rights);

}  // namespace ce
