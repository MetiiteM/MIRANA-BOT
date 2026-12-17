BYTES_PER_GB = 1_000_000_000


def gigabytes(value: int) -> str:
    """Format a byte count as a compact decimal gigabyte label."""
    precision = 2
    scale = 10**precision
    scaled = (value * scale + BYTES_PER_GB // 2) // BYTES_PER_GB
    while value > 0 and not scaled:
        precision += 1
        scale *= 10
        scaled = (value * scale + BYTES_PER_GB // 2) // BYTES_PER_GB
    whole, fraction = divmod(scaled, scale)
    return f"{whole}.{fraction:0{precision}d}".rstrip("0").rstrip(".")
