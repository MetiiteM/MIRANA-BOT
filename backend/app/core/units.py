def gibibytes(value: int) -> str:
    """Format a byte count as a compact decimal gigabyte label."""
    bytes_per_gib = 1024**3
    precision = 2
    scale = 10**precision
    scaled = (value * scale + bytes_per_gib // 2) // bytes_per_gib
    while value > 0 and not scaled:
        precision += 1
        scale *= 10
        scaled = (value * scale + bytes_per_gib // 2) // bytes_per_gib
    whole, fraction = divmod(scaled, scale)
    return f"{whole}.{fraction:0{precision}d}".rstrip("0").rstrip(".")
