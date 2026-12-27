/**
 * @file types.cpp
 * @brief Square names.
 */

#include "types.hpp"

namespace ce
{

std::string square_name(Square square)
{
    if (square == NO_SQUARE)
    {
        return "-";
    }
    return {static_cast<char>('a' + file_of(square)), static_cast<char>('1' + rank_of(square))};
}

}  // namespace ce
