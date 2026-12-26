/**
 * @file huge_pages.hpp
 * @brief An allocator for large tables that are read at random.
 */
#pragma once

#include <cstddef>
#include <memory>

#ifdef __linux__
#include <sys/mman.h>

#include <cstdlib>
#include <new>
#endif

namespace ce
{

// On Linux, asks for 2 MB pages instead of 4 KB ones, so that fewer lookups have to wait for an
// address translation. It is only a request: without huge pages the memory works as usual.
// Elsewhere this is std::allocator.
template <typename T>
struct HugePageAllocator
{
    using value_type = T;

    HugePageAllocator() = default;
    template <typename U>
    HugePageAllocator(const HugePageAllocator<U>&)
    {
    }

    T* allocate(std::size_t count)
    {
#ifdef __linux__
        constexpr std::size_t PAGE = std::size_t{2} << 20;
        if (count > (static_cast<std::size_t>(-1) - PAGE) / sizeof(T))
        {
            throw std::bad_array_new_length();
        }
        // aligned_alloc needs a multiple of the alignment.
        const std::size_t bytes = (count * sizeof(T) + PAGE - 1) / PAGE * PAGE;
        void* memory = std::aligned_alloc(PAGE, bytes);
        if (!memory)
        {
            throw std::bad_alloc();
        }
        madvise(memory, bytes, MADV_HUGEPAGE);
        return static_cast<T*>(memory);
#else
        return std::allocator<T>().allocate(count);
#endif
    }

    void deallocate(T* memory, std::size_t count)
    {
#ifdef __linux__
        static_cast<void>(count);
        std::free(memory);
#else
        std::allocator<T>().deallocate(memory, count);
#endif
    }

    template <typename U>
    bool operator==(const HugePageAllocator<U>&) const
    {
        return true;
    }
};

}  // namespace ce
