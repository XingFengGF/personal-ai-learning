/**
 * 生成 PWA PNG 图标（无第三方依赖：手写 PNG 编码 + 圆角矩形 SDF 光栅化）。
 *
 *   pnpm icons
 *
 * 产物：public/icons/icon-192.png、icon-512.png、maskable-512.png
 * 说明：maskable 版本把图形收进中心安全区（80%），四周用满底色，避免被系统裁成圆/
 * squircle 时切掉书页。SVG 源文件 icon.svg 供矢量场景使用。
 */
import { deflateSync } from 'node:zlib';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT_DIR = join(HERE, '..', 'public', 'icons');

const clamp01 = (value) => (value < 0 ? 0 : value > 1 ? 1 : value);

/** 圆角矩形有符号距离场：< 0 在内部。 */
function sdRoundRect(px, py, cx, cy, halfW, halfH, radius) {
  const qx = Math.abs(px - cx) - (halfW - radius);
  const qy = Math.abs(py - cy) - (halfH - radius);
  const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
  return outside + Math.min(Math.max(qx, qy), 0) - radius;
}

/** 把颜色按覆盖率 alpha 混合到 RGBA 缓冲区。 */
function blend(buffer, width, x, y, color, alpha) {
  if (alpha <= 0) return;
  const index = (y * width + x) * 4;
  const a = clamp01(alpha);
  const srcA = (color[3] ?? 255) / 255;
  const outA = a * srcA;
  const dstA = buffer[index + 3] / 255;
  const finalA = outA + dstA * (1 - outA);
  if (finalA <= 0) return;
  for (let channel = 0; channel < 3; channel += 1) {
    const src = color[channel];
    const dst = buffer[index + channel];
    buffer[index + channel] = Math.round((src * outA + dst * dstA * (1 - outA)) / finalA);
  }
  buffer[index + 3] = Math.round(finalA * 255);
}

function fillRoundRect(buffer, width, x, y, cx, cy, halfW, halfH, radius, color) {
  const distance = sdRoundRect(x, y, cx, cy, halfW, halfH, radius);
  blend(buffer, width, x, y, color, clamp01(0.5 - distance));
}

const lerp = (a, b, t) => Math.round(a + (b - a) * t);

/**
 * @param {number} size
 * @param {{ maskable?: boolean }} options
 * @returns {Buffer}
 */
function renderIcon(size, { maskable = false } = {}) {
  const buffer = Buffer.alloc(size * size * 4, 0);
  const center = size / 2;
  const inset = maskable ? size * 0.1 : 0;
  const radius = maskable ? 0 : size * 0.22;
  const half = size / 2 - inset;

  // 背景：靛蓝 → 天蓝 对角线渐变
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const t = clamp01((x + y) / (2 * size));
      const color = [lerp(79, 14, t), lerp(70, 165, t), lerp(229, 233, t), 255];
      if (maskable) {
        blend(buffer, size, x, y, color, 1);
      } else {
        fillRoundRect(buffer, size, x, y, center, center, half, half, radius, color);
      }
    }
  }

  // 书页：两块白色圆角矩形 + 中缝
  const scale = maskable ? size * 0.8 : size;
  const pageHalfW = scale * 0.16;
  const pageHalfH = scale * 0.23;
  const gap = scale * 0.022;
  const leftCx = center - gap - pageHalfW;
  const rightCx = center + gap + pageHalfW;
  const pageRadius = scale * 0.055;

  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      fillRoundRect(buffer, size, x, y, leftCx, center, pageHalfW, pageHalfH, pageRadius, [
        255, 255, 255, 246,
      ]);
      fillRoundRect(buffer, size, x, y, rightCx, center, pageHalfW, pageHalfH, pageRadius, [
        255, 255, 255, 214,
      ]);
    }
  }

  // 书页上的三条横线（用底色画，形成镂空观感）
  const lineColor = [79, 70, 229, 230];
  const lineHalfH = Math.max(1, scale * 0.012);
  const lineSpan = pageHalfW * 0.55;
  for (const lineOffset of [-0.42, 0, 0.42]) {
    const cy = center + lineOffset * pageHalfH;
    for (let y = 0; y < size; y += 1) {
      for (let x = 0; x < size; x += 1) {
        fillRoundRect(buffer, size, x, y, leftCx, cy, lineSpan, lineHalfH, lineHalfH, lineColor);
        fillRoundRect(buffer, size, x, y, rightCx, cy, lineSpan, lineHalfH, lineHalfH, lineColor);
      }
    }
  }

  return encodePng(size, size, buffer);
}

// --------------------------------------------------------------------- PNG

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(buffer) {
  let crc = 0xffffffff;
  for (const byte of buffer) {
    crc = CRC_TABLE[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length, 0);
  const typeAndData = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(typeAndData), 0);
  return Buffer.concat([length, typeAndData, crc]);
}

function encodePng(width, height, rgba) {
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 6; // color type: RGBA
  ihdr[10] = 0; // compression
  ihdr[11] = 0; // filter
  ihdr[12] = 0; // interlace

  const stride = width * 4;
  const raw = Buffer.alloc((stride + 1) * height);
  for (let y = 0; y < height; y += 1) {
    raw[y * (stride + 1)] = 0; // filter type: none
    rgba.copy(raw, y * (stride + 1) + 1, y * stride, (y + 1) * stride);
  }

  return Buffer.concat([
    signature,
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

// --------------------------------------------------------------------- main

mkdirSync(OUT_DIR, { recursive: true });

const targets = [
  { file: 'icon-192.png', size: 192, maskable: false },
  { file: 'icon-512.png', size: 512, maskable: false },
  { file: 'maskable-512.png', size: 512, maskable: true },
];

for (const target of targets) {
  const png = renderIcon(target.size, { maskable: target.maskable });
  const path = join(OUT_DIR, target.file);
  writeFileSync(path, png);
  console.log(`generated ${target.file} (${target.size}x${target.size}, ${png.length} bytes)`);
}