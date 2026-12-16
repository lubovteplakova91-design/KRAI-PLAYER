import os
import math
import zlib
import struct


def generate_krai_rgba(size: int) -> bytes:
    pixels = bytearray(size * size * 4)
    cx, cy = size / 2.0, size / 2.0
    radius = size * 0.44

    for y in range(size):
        for x in range(size):
            idx = (y * size + x) * 4
            dx, dy = x - cx, y - cy
            dist = math.hypot(dx, dy)

            rx = abs(dx) / (size * 0.48)
            ry = abs(dy) / (size * 0.48)
            box_dist = max(rx, ry)
            if rx > 0.75 and ry > 0.75:
                box_dist = 0.75 + 0.25 * (math.hypot(rx - 0.75, ry - 0.75) / 0.25)

            if box_dist > 1.0:
                pixels[idx:idx + 4] = b"\x00\x00\x00\x00"
                continue

            r, g, b, a = 7, 6, 13, 255
            glow = max(0.0, 1.0 - (dist / (size * 0.52)))
            r += int(42 * (glow ** 2.2))
            g += int(12 * (glow ** 2.2))
            b += int(76 * (glow ** 2.2))

            ring_diff = abs(dist - radius)
            if ring_diff < size * 0.045:
                intensity = (1.0 - (ring_diff / (size * 0.045))) ** 1.5
                grad = (x + y) / (2.0 * size)
                nr = int(157 + (224 - 157) * grad)
                ng = int(78 + (170 - 78) * grad)
                nb = int(221 + (255 - 221) * grad)
                r = min(255, int(r * (1 - intensity) + nr * intensity))
                g = min(255, int(g * (1 - intensity) + ng * intensity))
                b = min(255, int(b * (1 - intensity) + nb * intensity))

            nx = dx / (size * 0.24)
            ny = dy / (size * 0.24)
            in_k = False
            if -0.78 <= nx <= -0.42 and -0.85 <= ny <= 0.85:
                in_k = True
            if -0.45 <= nx <= 0.75 and -0.85 <= ny <= 0.05:
                if abs(ny - (-0.85 * ((nx + 0.45) / 1.20))) <= 0.22:
                    in_k = True
            if -0.45 <= nx <= 0.75 and -0.05 <= ny <= 0.85:
                if abs(ny - (0.85 * ((nx + 0.45) / 1.20))) <= 0.22:
                    in_k = True
            if 0.15 <= nx <= 0.78:
                if abs(ny) <= 0.42 * (1.0 - (nx - 0.15) / 0.63):
                    in_k = True

            if in_k:
                grad = (ny + 1.0) / 2.0
                r = int(235 - 45 * grad)
                g = int(190 - 95 * grad)
                b = 255

            if box_dist > 0.96:
                a = int(255 * max(0.0, (1.0 - box_dist) / 0.04))

            pixels[idx] = max(0, min(255, r))
            pixels[idx + 1] = max(0, min(255, g))
            pixels[idx + 2] = max(0, min(255, b))
            pixels[idx + 3] = max(0, min(255, a))

    return bytes(pixels)


def encode_png_rgba(width: int, height: int, rgba_bytes: bytes) -> bytes:
    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)
        raw_rows.extend(rgba_bytes[y * stride:(y + 1) * stride])
    compressed = zlib.compress(bytes(raw_rows), level=9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


def encode_ico(sizes=(16, 32, 48, 64, 128, 256)) -> bytes:
    blobs = [(s, encode_png_rgba(s, s, generate_krai_rgba(s))) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = bytearray()
    for s, blob in blobs:
        wb = 0 if s >= 256 else s
        hb = 0 if s >= 256 else s
        entries.extend(struct.pack("<BBBBHHII", wb, hb, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)
    return header + bytes(entries) + b"".join(b for _, b in blobs)


if __name__ == "__main__":
    os.makedirs("assets", exist_ok=True)
    with open("assets/krai_logo.png", "wb") as f:
        f.write(encode_png_rgba(512, 512, generate_krai_rgba(512)))
    with open("assets/krai.ico", "wb") as f:
        f.write(encode_ico())
    print("Готово: assets/krai_logo.png и assets/krai.ico созданы.")
