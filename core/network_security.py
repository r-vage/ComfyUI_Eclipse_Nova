# Limit upload sizes while reading streams.


async def read_stream_limited(
    stream,
    max_bytes: int,
    chunk_size: int = 64 * 1024,
    *,
    collect: bool = True,
) -> bytes:
    # Read either an aiohttp response stream or multipart body part without ever
    # retaining more than max_bytes in memory.
    chunks = bytearray()
    total = 0
    read_chunk = getattr(stream, "read_chunk", None)

    while True:
        chunk = (
            await read_chunk(chunk_size)
            if callable(read_chunk)
            else await stream.read(chunk_size)
        )
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"Payload exceeds the {max_bytes}-byte limit")
        if collect:
            chunks.extend(chunk)

    return bytes(chunks)
