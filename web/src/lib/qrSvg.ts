/**
 * Pure TypeScript Minimal SVG QR-Code Matrix & Path Generator (`qrSvg.ts`).
 *
 * Zero external dependencies. Implements ISO/IEC 18004 Byte-mode (UTF-8) QR Code
 * encoding across Versions 1..12 at Error Correction Levels `L` and `M`:
 *   - GF(256) Reed-Solomon polynomial division (`0x11d`) & multi-block interleaving
 *   - Finder, separator, timing, alignment, dark-module, BCH `(15,5)` format,
 *     and Golay `(18,6)` version patterns
 *   - Full 8-mask evaluation under the 4 ISO penalty rules (`N1..N4`)
 *   - Horizontal run-merged compact SVG `<path d="...">` builder (`< 2 KB`)
 *     for declarative React `<svg>` rendering and Shabbos Dual-Band `@media print`
 */

export type QrEccLevel = "L" | "M";

export interface QrEncodeOptions {
  /** Error correction level (default `"M"`, automatically falling back to `"L"` if needed to fit V12). */
  readonly ecc?: QrEccLevel | undefined;
  /** Optional minimum QR version (`1..12`). */
  readonly minVersion?: number | undefined;
}

export interface QrMatrix {
  readonly version: number;
  readonly size: number;
  readonly ecc: QrEccLevel;
  readonly mask: number;
  /** Row-major `size x size` boolean grid (`true` = dark module). */
  readonly modules: readonly (readonly boolean[])[];
}

export interface QrSvgPathData {
  readonly version: number;
  readonly moduleCount: number;
  readonly quietZone: number;
  readonly viewBoxSize: number;
  /** Compact run-merged SVG `<path d="...">` covering all dark modules. */
  readonly pathD: string;
}

export interface QrSvgMarkupOptions extends QrEncodeOptions {
  /** Quiet-zone margin in modules (default `2`). */
  readonly quietZone?: number | undefined;
  /** Pixel width/height attribute on `<svg>` (omit for responsive CSS sizing). */
  readonly pixelSize?: number | undefined;
  readonly darkColor?: string | undefined;
  readonly lightColor?: string | undefined;
  readonly ariaLabel?: string | undefined;
}

/**
 * ISO/IEC 18004 Table 9 per-version block specifications for Versions 1..12:
 * `[eccCodewordsPerBlock, group1Blocks, group1DataCodewords, group2Blocks]`
 * (`group2DataCodewords` is always `group1DataCodewords + 1`).
 */
type VersionBlockSpec = readonly [
  eccPerBlock: number,
  g1Blocks: number,
  g1Data: number,
  g2Blocks: number,
];

const BLOCK_SPECS_L: readonly VersionBlockSpec[] = [
  [7, 1, 19, 0], // V1:  26 total
  [10, 1, 34, 0], // V2:  44 total
  [15, 1, 55, 0], // V3:  70 total
  [20, 1, 80, 0], // V4: 100 total
  [26, 1, 108, 0], // V5: 134 total
  [18, 2, 68, 0], // V6: 172 total
  [20, 2, 78, 0], // V7: 196 total
  [24, 2, 97, 0], // V8: 242 total
  [30, 2, 116, 0], // V9: 292 total
  [18, 2, 68, 2], // V10: 346 total
  [20, 4, 81, 0], // V11: 404 total
  [24, 2, 92, 2], // V12: 466 total
];

const BLOCK_SPECS_M: readonly VersionBlockSpec[] = [
  [10, 1, 16, 0], // V1:  26 total
  [16, 1, 28, 0], // V2:  44 total
  [26, 1, 44, 0], // V3:  70 total
  [18, 2, 32, 0], // V4: 100 total
  [24, 2, 43, 0], // V5: 134 total
  [16, 4, 27, 0], // V6: 172 total
  [18, 4, 31, 0], // V7: 196 total
  [22, 2, 38, 2], // V8: 242 total
  [22, 3, 36, 2], // V9: 292 total
  [26, 4, 43, 1], // V10: 346 total
  [30, 1, 50, 4], // V11: 404 total
  [22, 6, 36, 2], // V12: 466 total
];

/** Alignment pattern center coordinates for Versions 1..12 (ISO Annex E). */
const ALIGNMENT_CENTERS: readonly (readonly number[])[] = [
  [], // V1
  [6, 18], // V2
  [6, 22], // V3
  [6, 26], // V4
  [6, 30], // V5
  [6, 34], // V6
  [6, 22, 38], // V7
  [6, 24, 42], // V8
  [6, 26, 46], // V9
  [6, 28, 50], // V10
  [6, 30, 54], // V11
  [6, 32, 58], // V12
];

const MAX_QR_VERSION = 12;

/* --------------------------------------------------------------------------
   GF(256) Arithmetic & Reed-Solomon Syndrome Generator (Primitive 0x11d)
   -------------------------------------------------------------------------- */

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);

(() => {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_EXP[i + 255] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if ((x & 0x100) !== 0) {
      x ^= 0x11d;
    }
  }
  GF_EXP[510] = GF_EXP[255] ?? 1;
  GF_EXP[511] = GF_EXP[256] ?? 1;
})();

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  const logA = GF_LOG[a] ?? 0;
  const logB = GF_LOG[b] ?? 0;
  return GF_EXP[logA + logB] ?? 0;
}

const RS_GEN_CACHE = new Map<number, Uint8Array>();

function getRsGeneratorPoly(degree: number): Uint8Array {
  const cached = RS_GEN_CACHE.get(degree);
  if (cached !== undefined) return cached;

  // Monic generator polynomial coefficients (excluding leading x^degree = 1)
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i++) {
    const root = GF_EXP[i] ?? 1;
    const next = new Uint8Array(poly.length + 1);
    for (let j = 0; j < poly.length; j++) {
      const coeff = poly[j] ?? 0;
      next[j] = (next[j] ?? 0) ^ coeff;
      next[j + 1] = (next[j + 1] ?? 0) ^ gfMul(coeff, root);
    }
    poly = next;
  }
  const tail = poly.slice(1);
  RS_GEN_CACHE.set(degree, tail);
  return tail;
}

function computeRsRemainder(data: Uint8Array, eccLen: number): Uint8Array {
  const gen = getRsGeneratorPoly(eccLen);
  const rem = new Uint8Array(eccLen);
  for (const byte of data) {
    const factor = byte ^ (rem[0] ?? 0);
    rem.copyWithin(0, 1);
    rem[eccLen - 1] = 0;
    if (factor !== 0) {
      for (let j = 0; j < eccLen; j++) {
        rem[j] = (rem[j] ?? 0) ^ gfMul(gen[j] ?? 0, factor);
      }
    }
  }
  return rem;
}

/* --------------------------------------------------------------------------
   Bit Buffer, Version Selection & Interleaved Codeword Stream
   -------------------------------------------------------------------------- */

function getSpecTable(ecc: QrEccLevel): readonly VersionBlockSpec[] {
  return ecc === "L" ? BLOCK_SPECS_L : BLOCK_SPECS_M;
}

function totalDataCapacityBytes(spec: VersionBlockSpec): number {
  const [, g1Blocks, g1Data, g2Blocks] = spec;
  return g1Blocks * g1Data + g2Blocks * (g1Data + 1);
}

function charCountIndicatorBits(version: number): number {
  // ISO Table 3 for Byte mode (`0100`): V1..9 -> 8 bits, V10..26 -> 16 bits
  return version <= 9 ? 8 : 16;
}

function selectVersionAndEcc(
  payloadLen: number,
  preferredEcc: QrEccLevel,
  minVersion: number,
): { readonly version: number; readonly ecc: QrEccLevel; readonly spec: VersionBlockSpec } {
  const startVer = Math.max(1, Math.min(MAX_QR_VERSION, Math.trunc(minVersion)));
  const eccOrder: readonly QrEccLevel[] =
    preferredEcc === "M" ? ["M", "L"] : ["L"];

  for (const ecc of eccOrder) {
    const table = getSpecTable(ecc);
    for (let v = startVer; v <= MAX_QR_VERSION; v++) {
      const spec = table[v - 1];
      if (spec === undefined) continue;
      const capBits = totalDataCapacityBytes(spec) * 8;
      const neededBits = 4 + charCountIndicatorBits(v) + payloadLen * 8;
      if (neededBits <= capBits) {
        return { version: v, ecc, spec };
      }
    }
  }

  throw new Error(
    `QR payload (${String(payloadLen)} UTF-8 bytes) exceeds Version ${String(MAX_QR_VERSION)} capacity`,
  );
}

function buildDataCodewords(
  utf8Bytes: Uint8Array,
  version: number,
  spec: VersionBlockSpec,
): Uint8Array {
  const totalDataBytes = totalDataCapacityBytes(spec);
  const totalBitsCap = totalDataBytes * 8;
  const bits: number[] = [];

  const pushBits = (val: number, count: number): void => {
    for (let i = count - 1; i >= 0; i--) {
      bits.push((val >>> i) & 1);
    }
  };

  // Mode indicator for Byte mode = `0100` (4)
  pushBits(0b0100, 4);
  pushBits(utf8Bytes.length, charCountIndicatorBits(version));
  for (const b of utf8Bytes) {
    pushBits(b, 8);
  }

  // Terminator: up to 4 zero bits
  const terminatorLen = Math.min(4, totalBitsCap - bits.length);
  pushBits(0, terminatorLen);

  // Pad to next byte boundary
  while (bits.length % 8 !== 0) {
    bits.push(0);
  }

  const out = new Uint8Array(totalDataBytes);
  let byteIdx = 0;
  for (let i = 0; i < bits.length; i += 8) {
    let val = 0;
    for (let k = 0; k < 8; k++) {
      val = (val << 1) | (bits[i + k] ?? 0);
    }
    out[byteIdx++] = val;
  }

  // Alternating pad codewords `0xEC` (236) and `0x11` (17)
  let padToggle = 0;
  while (byteIdx < totalDataBytes) {
    out[byteIdx++] = padToggle === 0 ? 0xec : 0x11;
    padToggle ^= 1;
  }
  return out;
}

function interleaveBlocks(dataCodewords: Uint8Array, spec: VersionBlockSpec): Uint8Array {
  const [eccPerBlock, g1Blocks, g1Data, g2Blocks] = spec;
  const g2Data = g1Data + 1;
  const totalBlocks = g1Blocks + g2Blocks;

  const dataBlocks: Uint8Array[] = [];
  const eccBlocks: Uint8Array[] = [];
  let offset = 0;

  for (let b = 0; b < totalBlocks; b++) {
    const len = b < g1Blocks ? g1Data : g2Data;
    const slice = dataCodewords.subarray(offset, offset + len);
    offset += len;
    dataBlocks.push(slice);
    eccBlocks.push(computeRsRemainder(slice, eccPerBlock));
  }

  const totalCodewords = dataCodewords.length + totalBlocks * eccPerBlock;
  const result = new Uint8Array(totalCodewords);
  let pos = 0;
  const maxDataLen = g2Blocks > 0 ? g2Data : g1Data;

  for (let col = 0; col < maxDataLen; col++) {
    for (const blk of dataBlocks) {
      if (col < blk.length) {
        result[pos++] = blk[col] ?? 0;
      }
    }
  }
  for (let col = 0; col < eccPerBlock; col++) {
    for (const blk of eccBlocks) {
      result[pos++] = blk[col] ?? 0;
    }
  }

  return result;
}

/* --------------------------------------------------------------------------
   Matrix Construction, Function Patterns, Masking & Penalty Scoring
   -------------------------------------------------------------------------- */

interface MutableQrGrid {
  readonly size: number;
  readonly modules: Uint8Array; // 0 = light, 1 = dark
  readonly isFunction: Uint8Array; // 1 = reserved function module, 0 = data/ecc
}

function createGrid(version: number): MutableQrGrid {
  const size = version * 4 + 17;
  return {
    size,
    modules: new Uint8Array(size * size),
    isFunction: new Uint8Array(size * size),
  };
}

function setFunctionModule(grid: MutableQrGrid, row: number, col: number, dark: boolean): void {
  if (row < 0 || row >= grid.size || col < 0 || col >= grid.size) return;
  const idx = row * grid.size + col;
  grid.modules[idx] = dark ? 1 : 0;
  grid.isFunction[idx] = 1;
}

function drawFinderAndSeparator(grid: MutableQrGrid, centerRow: number, centerCol: number): void {
  for (let dy = -4; dy <= 4; dy++) {
    for (let dx = -4; dx <= 4; dx++) {
      const dist = Math.max(Math.abs(dx), Math.abs(dy));
      const dark = dist !== 2 && dist !== 4;
      setFunctionModule(grid, centerRow + dy, centerCol + dx, dark);
    }
  }
}

function drawAlignmentPattern(grid: MutableQrGrid, centerRow: number, centerCol: number): void {
  for (let dy = -2; dy <= 2; dy++) {
    for (let dx = -2; dx <= 2; dx++) {
      const dist = Math.max(Math.abs(dx), Math.abs(dy));
      setFunctionModule(grid, centerRow + dy, centerCol + dx, dist !== 1);
    }
  }
}

function computeFormatBits(ecc: QrEccLevel, mask: number): number {
  // Format ECC indicator: L = 01 (1), M = 00 (0)
  const eccBits = ecc === "L" ? 0b01 : 0b00;
  const data5 = (eccBits << 3) | (mask & 0b111);
  let rem = data5;
  for (let i = 0; i < 10; i++) {
    rem = (rem << 1) ^ (((rem >>> 9) & 1) * 0x537);
  }
  return ((data5 << 10) | rem) ^ 0x5412;
}

function drawFormatModules(grid: MutableQrGrid, ecc: QrEccLevel, mask: number): void {
  const bits = computeFormatBits(ecc, mask);
  const size = grid.size;

  // Copy 1: around top-left finder
  for (let i = 0; i <= 5; i++) setFunctionModule(grid, 8, i, ((bits >>> i) & 1) !== 0);
  setFunctionModule(grid, 8, 7, ((bits >>> 6) & 1) !== 0);
  setFunctionModule(grid, 8, 8, ((bits >>> 7) & 1) !== 0);
  setFunctionModule(grid, 7, 8, ((bits >>> 8) & 1) !== 0);
  for (let i = 9; i < 15; i++) {
    setFunctionModule(grid, 14 - i, 8, ((bits >>> i) & 1) !== 0);
  }

  // Copy 2: top-right row 8 & bottom-left col 8
  for (let i = 0; i < 8; i++) {
    setFunctionModule(grid, 8, size - 1 - i, ((bits >>> i) & 1) !== 0);
  }
  for (let i = 8; i < 15; i++) {
    setFunctionModule(grid, size - 15 + i, 8, ((bits >>> i) & 1) !== 0);
  }

  // Always-dark module
  setFunctionModule(grid, size - 8, 8, true);
}

function computeVersionBits(version: number): number {
  let rem = version;
  for (let i = 0; i < 12; i++) {
    rem = (rem << 1) ^ (((rem >>> 11) & 1) * 0x1f25);
  }
  return (version << 12) | rem;
}

function drawFunctionPatterns(grid: MutableQrGrid, version: number, ecc: QrEccLevel): void {
  const size = grid.size;

  // Timing lines (drawn first so finder separators overwrite ends cleanly)
  for (let i = 0; i < size; i++) {
    const dark = i % 2 === 0;
    setFunctionModule(grid, 6, i, dark);
    setFunctionModule(grid, i, 6, dark);
  }

  // 3 Finder patterns + 1-module white separators
  drawFinderAndSeparator(grid, 3, 3);
  drawFinderAndSeparator(grid, 3, size - 4);
  drawFinderAndSeparator(grid, size - 4, 3);

  // Alignment patterns (skip the 3 corners occupied by finders)
  const centers = ALIGNMENT_CENTERS[version - 1] ?? [];
  for (let i = 0; i < centers.length; i++) {
    for (let j = 0; j < centers.length; j++) {
      if (
        (i === 0 && j === 0) ||
        (i === 0 && j === centers.length - 1) ||
        (i === centers.length - 1 && j === 0)
      ) {
        continue;
      }
      const r = centers[i];
      const c = centers[j];
      if (r !== undefined && c !== undefined) {
        drawAlignmentPattern(grid, r, c);
      }
    }
  }

  // Reserve format info slots
  drawFormatModules(grid, ecc, 0);

  // Version info blocks for V7+
  if (version >= 7) {
    const vBits = computeVersionBits(version);
    for (let i = 0; i < 18; i++) {
      const dark = ((vBits >>> i) & 1) !== 0;
      const a = Math.floor(i / 3);
      const b = (i % 3) + size - 11;
      setFunctionModule(grid, b, a, dark);
      setFunctionModule(grid, a, b, dark);
    }
  }
}

function placeCodewordsZigzag(grid: MutableQrGrid, codewords: Uint8Array): void {
  const size = grid.size;
  let bitIdx = 0;
  const totalBits = codewords.length * 8;

  // 2-column vertical zigzag from right to left, skipping vertical timing column 6
  for (let rightCol = size - 1; rightCol >= 1; rightCol -= 2) {
    if (rightCol === 6) rightCol = 5;
    const upward = ((rightCol + 1) & 2) === 0;
    for (let step = 0; step < size; step++) {
      const row = upward ? size - 1 - step : step;
      for (let dx = 0; dx < 2; dx++) {
        const col = rightCol - dx;
        const cell = row * size + col;
        if ((grid.isFunction[cell] ?? 0) !== 0) continue;
        let dark = false;
        if (bitIdx < totalBits) {
          const byte = codewords[bitIdx >>> 3] ?? 0;
          dark = ((byte >>> (7 - (bitIdx & 7))) & 1) !== 0;
          bitIdx++;
        }
        grid.modules[cell] = dark ? 1 : 0;
      }
    }
  }
}

function maskPredicate(mask: number, row: number, col: number): boolean {
  switch (mask) {
    case 0:
      return (row + col) % 2 === 0;
    case 1:
      return row % 2 === 0;
    case 2:
      return col % 3 === 0;
    case 3:
      return (row + col) % 3 === 0;
    case 4:
      return (Math.floor(row / 2) + Math.floor(col / 3)) % 2 === 0;
    case 5:
      return ((row * col) % 2) + ((row * col) % 3) === 0;
    case 6:
      return (((row * col) % 2) + ((row * col) % 3)) % 2 === 0;
    default:
      return (((row + col) % 2) + ((row * col) % 3)) % 2 === 0;
  }
}

function applyDataMask(grid: MutableQrGrid, mask: number): void {
  const size = grid.size;
  for (let r = 0; r < size; r++) {
    for (let c = 0; c < size; c++) {
      const idx = r * size + c;
      if ((grid.isFunction[idx] ?? 0) === 0 && maskPredicate(mask, r, c)) {
        grid.modules[idx] = (grid.modules[idx] ?? 0) ^ 1;
      }
    }
  }
}

function computePenaltyScore(grid: MutableQrGrid): number {
  const size = grid.size;
  const mods = grid.modules;
  let penalty = 0;

  // N1: Adjacent same-color runs >= 5 in rows & columns + N3: 1:1:3:1:1 finder-like patterns
  const scoreLine = (getBit: (i: number) => number): void => {
    let runColor = getBit(0);
    let runLen = 1;
    const history = [0, 0, 0, 0, 0, 0, 0];

    const pushRun = (len: number): void => {
      history.copyWithin(0, 1);
      history[6] = len;
    };

    // Virtual 4-light quiet zone before line start
    pushRun(4);

    for (let i = 1; i < size; i++) {
      const c = getBit(i);
      if (c === runColor) {
        runLen++;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        pushRun(runLen);
        if (runColor === 0) {
          penalty += checkFinderHistory(history);
        }
        runColor = c;
        runLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);
    pushRun(runLen);
    if (runColor === 1) {
      // Append virtual 4-light quiet zone at end
      pushRun(4);
    } else {
      // Line ended in light run: pad it by 4 quiet-zone modules
      history[6] = (history[6] ?? 0) + 4;
    }
    penalty += checkFinderHistory(history);
  };

  for (let r = 0; r < size; r++) {
    scoreLine((c) => mods[r * size + c] ?? 0);
  }
  for (let c = 0; c < size; c++) {
    scoreLine((r) => mods[r * size + c] ?? 0);
  }

  // N2: 2x2 same-color blocks
  for (let r = 0; r + 1 < size; r++) {
    for (let c = 0; c + 1 < size; c++) {
      const b = mods[r * size + c] ?? 0;
      if (
        b === (mods[r * size + c + 1] ?? 0) &&
        b === (mods[(r + 1) * size + c] ?? 0) &&
        b === (mods[(r + 1) * size + c + 1] ?? 0)
      ) {
        penalty += 3;
      }
    }
  }

  // N4: Dark/light module balance
  let darkCount = 0;
  for (const m of mods) {
    if (m !== 0) darkCount++;
  }
  const total = size * size;
  const kSteps = Math.ceil(Math.abs(darkCount * 20 - total * 10) / total) - 1;
  if (kSteps > 0) {
    penalty += kSteps * 10;
  }

  return penalty;
}

function checkFinderHistory(h: readonly number[]): number {
  // h = [lightBefore, dark1, light1, dark3, light1, dark1, lightAfter]
  const unit = h[1] ?? 0;
  if (
    unit > 0 &&
    h[2] === unit &&
    h[3] === unit * 3 &&
    h[4] === unit &&
    h[5] === unit &&
    ((h[0] ?? 0) >= unit * 4 || (h[6] ?? 0) >= unit * 4)
  ) {
    return 40;
  }
  return 0;
}

/**
 * Encode a UTF-8 string (URL, `#layer=...` link, or Hebrew label) into an
 * ISO/IEC 18004 QR Code matrix (`Versions 1..12`).
 */
export function encodeQrMatrix(text: string, options?: QrEncodeOptions): QrMatrix {
  const utf8 = new TextEncoder().encode(text);
  const { version, ecc, spec } = selectVersionAndEcc(
    utf8.length,
    options?.ecc ?? "M",
    options?.minVersion ?? 1,
  );

  const dataCw = buildDataCodewords(utf8, version, spec);
  const fullCw = interleaveBlocks(dataCw, spec);

  const baseGrid = createGrid(version);
  drawFunctionPatterns(baseGrid, version, ecc);
  placeCodewordsZigzag(baseGrid, fullCw);

  let bestMask = 0;
  let bestPenalty = Number.POSITIVE_INFINITY;
  let bestModules: Uint8Array = baseGrid.modules;

  for (let mask = 0; mask < 8; mask++) {
    const candidate: MutableQrGrid = {
      size: baseGrid.size,
      modules: new Uint8Array(baseGrid.modules),
      isFunction: baseGrid.isFunction,
    };
    applyDataMask(candidate, mask);
    drawFormatModules(candidate, ecc, mask);
    const pen = computePenaltyScore(candidate);
    if (pen < bestPenalty) {
      bestPenalty = pen;
      bestMask = mask;
      bestModules = candidate.modules;
    }
  }

  const size = baseGrid.size;
  const rows: boolean[][] = [];
  for (let r = 0; r < size; r++) {
    const row: boolean[] = [];
    for (let c = 0; c < size; c++) {
      row.push((bestModules[r * size + c] ?? 0) !== 0);
    }
    rows.push(row);
  }

  return {
    version,
    size,
    ecc,
    mask: bestMask,
    modules: rows,
  };
}

/**
 * Convert a `QrMatrix` into compact 2D-rectangle-merged SVG `<path d="...">`
 * geometry suitable for declarative React `<svg>` rendering and crisp `@media print`.
 */
export function buildQrSvgPath(matrix: QrMatrix, quietZone = 2): QrSvgPathData {
  const margin = Math.max(0, Math.trunc(quietZone));
  const size = matrix.size;
  const visited = new Uint8Array(size * size);
  const cmds: string[] = [];
  let prevX = 0;
  let prevY = 0;
  let hasFirst = false;

  for (let r = 0; r < size; r++) {
    const row = matrix.modules[r];
    if (row === undefined) continue;
    let c = 0;
    while (c < size) {
      if (row[c] !== true || (visited[r * size + c] ?? 0) !== 0) {
        c++;
        continue;
      }
      let runEnd = c + 1;
      while (
        runEnd < size &&
        row[runEnd] === true &&
        (visited[r * size + runEnd] ?? 0) === 0
      ) {
        runEnd++;
      }

      // Extend rectangle downward across identical unvisited dark spans
      let height = 1;
      while (r + height < size) {
        const nextRow = matrix.modules[r + height];
        if (nextRow === undefined) break;
        let canExtend = true;
        for (let cc = c; cc < runEnd; cc++) {
          if (nextRow[cc] !== true || (visited[(r + height) * size + cc] ?? 0) !== 0) {
            canExtend = false;
            break;
          }
        }
        if (!canExtend) break;
        height++;
      }

      for (let dr = 0; dr < height; dr++) {
        for (let cc = c; cc < runEnd; cc++) {
          visited[(r + dr) * size + cc] = 1;
        }
      }

      const w = runEnd - c;
      const x = c + margin;
      const y = r + margin;
      if (!hasFirst) {
        cmds.push(`M${String(x)} ${String(y)}h${String(w)}v${String(height)}h-${String(w)}z`);
        hasFirst = true;
      } else {
        const dx = x - prevX;
        const dy = y - prevY;
        const dyPart = dy < 0 ? String(dy) : ` ${String(dy)}`;
        cmds.push(`m${String(dx)}${dyPart}h${String(w)}v${String(height)}h-${String(w)}z`);
      }
      prevX = x;
      prevY = y;
      c = runEnd;
    }
  }

  return {
    version: matrix.version,
    moduleCount: size,
    quietZone: margin,
    viewBoxSize: size + margin * 2,
    pathD: cmds.join(""),
  };
}

function escapeXmlAttr(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/**
 * Render a standalone, accessible `<svg>` markup string for `text` (useful for
 * print stylesheets, downloadable source sheets, and snapshot verification).
 */
export function renderQrSvgMarkup(text: string, options?: QrSvgMarkupOptions): string {
  const matrix = encodeQrMatrix(text, options);
  const pathData = buildQrSvgPath(matrix, options?.quietZone ?? 2);
  const vb = String(pathData.viewBoxSize);
  const dark = escapeXmlAttr(options?.darkColor || "#1a1815");
  const light = escapeXmlAttr(options?.lightColor || "#ffffff");
  const label = escapeXmlAttr(options?.ariaLabel || "QR Code");
  const sizeAttrs =
    options?.pixelSize !== undefined && options.pixelSize > 0
      ? ` width="${String(Math.trunc(options.pixelSize))}" height="${String(Math.trunc(options.pixelSize))}"`
      : "";

  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${vb} ${vb}"${sizeAttrs} shape-rendering="crispEdges" role="img" aria-label="${label}"><rect width="${vb}" height="${vb}" fill="${light}"/><path d="${pathData.pathD}" fill="${dark}"/></svg>`;
}
