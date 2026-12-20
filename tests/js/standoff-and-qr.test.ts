import assert from "node:assert/strict";
import { describe, it } from "node:test";
import zlib from "node:zlib";

import {
  anchorTextQuoteSelector,
  createTextQuoteSelector,
  decodeBase64Url,
  decodeStandoffLayerFromHash,
  encodeBase64Url,
  encodeStandoffLayerToHash,
  MAX_DECOMPRESSED_LAYER_BYTES,
  MAX_ENCODED_LAYER_CHARS,
  type StandoffLayerPack,
} from "../../web/src/lib/standoffShare.ts";
import {
  buildQrSvgPath,
  encodeQrMatrix,
  renderQrSvgMarkup,
  type QrMatrix,
} from "../../web/src/lib/qrSvg.ts";

describe("Zero-Backend Standoff Chavrusa Layer (TextQuoteSelector + gzip #layer=)", () => {
  it("re-anchors W3C TextQuoteSelector across nikud toggles, maqaf shifts, and duplicate phrases", () => {
    const pointed =
      "וּכְשֶׁבָּא יוֹם הַשַּׁבָּת נַעֲשֶׂה בְּחִינַת נֶפֶשׁ בַּבְּרִיאָה, וְכֵן יוֹם הַשַּׁבָּת מְאַחֵד אֶת הַשְּׁבָטִים.";
    const secondIdx = pointed.lastIndexOf("יוֹם הַשַּׁבָּת");
    const selector = createTextQuoteSelector(
      pointed,
      secondIdx,
      secondIdx + "יוֹם הַשַּׁבָּת".length,
      18,
    );
    assert.ok(selector !== null);
    assert.equal(selector.type, "TextQuoteSelector");

    // Re-anchor onto unpointed text with maqaf added: must select the SECOND occurrence via prefix/suffix!
    const unpointedEdited =
      "וכשבא יום־השבת נעשה בחינת נפש בבריאה, וכן יום־השבת מאחד את השבטים.";
    const anchored = anchorTextQuoteSelector(unpointedEdited, selector);
    assert.ok(anchored !== null);
    assert.equal(anchored.matchedText, "יום־השבת");
    assert.equal(anchored.start, unpointedEdited.lastIndexOf("יום־השבת"));
  });

  it("round-trips gzipped base64url #layer=... packs cleanly", async () => {
    const pack: StandoffLayerPack = {
      v: 1,
      maamarId: "vayeshev-5671-01",
      lens: 3,
      title: "חברותא ליל שישי",
      annotations: [
        {
          id: "ann-1",
          segIndex: 2,
          tier: "core_yesod",
          selector: {
            type: "TextQuoteSelector",
            exact: "דשבת הוא מאחד אותם",
            prefix: "משיג כח הכללי, ",
            suffix: ", וכמו כן",
          },
          note: "השוה לדברי המהר״ל בגבורות ה׳",
          createdAt: 1735000000000,
        },
      ],
    };

    const hash = await encodeStandoffLayerToHash(pack);
    assert.ok(hash.startsWith("#layer="));
    assert.ok(hash.length < MAX_ENCODED_LAYER_CHARS);

    const decoded = await decodeStandoffLayerFromHash(
      `https://shem-mishmuel.slaks.net/maamar/vayeshev-5671-01${hash}`,
    );
    assert.equal(decoded.ok, true);
    assert.deepEqual(decoded.pack, pack);
  });

  it("rejects malformed hashes, schema violations, oversized URLs, and gzip decompression bombs", async () => {
    assert.equal((await decodeStandoffLayerFromHash("")).ok, false);
    assert.equal((await decodeStandoffLayerFromHash("#layer=!!!not-base64!!!")).ok, false);
    assert.equal(
      (await decodeStandoffLayerFromHash(`#layer=${"A".repeat(MAX_ENCODED_LAYER_CHARS + 10)}`)).ok,
      false,
    );

    // Construct a small gzip bomb: 120 KB (> 32 KB limit) of zeros compresses to ~160 bytes!
    const hugeJson = JSON.stringify({
      v: 1,
      maamarId: "vayeshev-5671-01",
      annotations: [],
      pad: "א".repeat(MAX_DECOMPRESSED_LAYER_BYTES + 20000),
    });
    const compressedBomb = zlib.gzipSync(Buffer.from(hugeJson, "utf8"));
    const bombToken = encodeBase64Url(new Uint8Array(compressedBomb));
    assert.ok(bombToken.length < MAX_ENCODED_LAYER_CHARS, "bomb fits easily under encoded char limit");

    const bombResult = await decodeStandoffLayerFromHash(`#layer=${bombToken}`);
    assert.equal(bombResult.ok, false);
    assert.match(bombResult.error, /exceeds|limit/i);

    // Verify pure base64url codec on arbitrary byte lengths 0..31
    for (let len = 0; len < 32; len++) {
      const sample = new Uint8Array(len);
      for (let i = 0; i < len; i++) sample[i] = (i * 73 + 19) & 0xff;
      const b64 = encodeBase64Url(sample);
      assert.ok(!b64.includes("+") && !b64.includes("/") && !b64.includes("="));
      const back = decodeBase64Url(b64);
      assert.deepEqual(back, sample);
    }
  });
});

/* --------------------------------------------------------------------------
   Independent QR Matrix Reader Helper (verifies genuine scannable Byte-mode QR!)
   -------------------------------------------------------------------------- */

function buildFunctionMaskForVerify(version: number): boolean[][] {
  const size = version * 4 + 17;
  const fn: boolean[][] = Array.from({ length: size }, () => new Array<boolean>(size).fill(false));
  const mark = (r: number, c: number): void => {
    if (r >= 0 && r < size && c >= 0 && c < size) {
      const row = fn[r];
      if (row !== undefined) row[c] = true;
    }
  };
  for (let i = 0; i < size; i++) {
    mark(6, i);
    mark(i, 6);
  }
  for (const [cr, cc] of [
    [3, 3],
    [3, size - 4],
    [size - 4, 3],
  ] as const) {
    for (let dy = -4; dy <= 4; dy++) {
      for (let dx = -4; dx <= 4; dx++) mark(cr + dy, cc + dx);
    }
  }
  const centersByV: readonly (readonly number[])[] = [
    [],
    [6, 18],
    [6, 22],
    [6, 26],
    [6, 30],
    [6, 34],
    [6, 22, 38],
    [6, 24, 42],
  ];
  const centers = centersByV[version - 1] ?? [];
  for (let i = 0; i < centers.length; i++) {
    for (let j = 0; j < centers.length; j++) {
      if (
        (i === 0 && j === 0) ||
        (i === 0 && j === centers.length - 1) ||
        (i === centers.length - 1 && j === 0)
      ) {
        continue;
      }
      for (let dy = -2; dy <= 2; dy++) {
        for (let dx = -2; dx <= 2; dx++) mark((centers[i] ?? 0) + dy, (centers[j] ?? 0) + dx);
      }
    }
  }
  for (let i = 0; i <= 8; i++) {
    mark(8, i);
    mark(i, 8);
  }
  for (let i = 0; i < 8; i++) {
    mark(8, size - 1 - i);
    mark(size - 1 - i, 8);
  }
  if (version >= 7) {
    for (let i = 0; i < 18; i++) {
      const a = Math.floor(i / 3);
      const b = (i % 3) + size - 11;
      mark(b, a);
      mark(a, b);
    }
  }
  return fn;
}

function unmaskBit(mask: number, r: number, c: number, dark: boolean): number {
  let flip: boolean;
  switch (mask) {
    case 0:
      flip = (r + c) % 2 === 0;
      break;
    case 1:
      flip = r % 2 === 0;
      break;
    case 2:
      flip = c % 3 === 0;
      break;
    case 3:
      flip = (r + c) % 3 === 0;
      break;
    case 4:
      flip = (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
      break;
    case 5:
      flip = ((r * c) % 2) + ((r * c) % 3) === 0;
      break;
    case 6:
      flip = (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
      break;
    default:
      flip = (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
      break;
  }
  return (dark ? 1 : 0) ^ (flip ? 1 : 0);
}

function decodeSingleBlockQrPayload(qr: QrMatrix): string {
  const fn = buildFunctionMaskForVerify(qr.version);
  const bits: number[] = [];
  for (let rightCol = qr.size - 1; rightCol >= 1; rightCol -= 2) {
    if (rightCol === 6) rightCol = 5;
    const upward = ((rightCol + 1) & 2) === 0;
    for (let step = 0; step < qr.size; step++) {
      const r = upward ? qr.size - 1 - step : step;
      for (let dx = 0; dx < 2; dx++) {
        const c = rightCol - dx;
        if (fn[r]?.[c] === true) continue;
        const dark = qr.modules[r]?.[c] === true;
        bits.push(unmaskBit(qr.mask, r, c, dark));
      }
    }
  }
  const readBits = (offset: number, len: number): number => {
    let val = 0;
    for (let i = 0; i < len; i++) val = (val << 1) | (bits[offset + i] ?? 0);
    return val;
  };
  const mode = readBits(0, 4);
  assert.equal(mode, 0b0100, "Byte mode indicator must be 0100");
  const byteLen = readBits(4, 8);
  const out = new Uint8Array(byteLen);
  for (let i = 0; i < byteLen; i++) {
    out[i] = readBits(12 + i * 8, 8);
  }
  return new TextDecoder().decode(out);
}

describe("Pure TypeScript Compact SVG QR Generator (qrSvg.ts)", () => {
  it("encodes scannable ISO/IEC 18004 QR matrices whose unmasked zigzag bits decode back verbatim", () => {
    const url = "https://shem-mishmuel.slaks.net/maamar/vayeshev-5671-01?lens=2";
    const qr = encodeQrMatrix(url, { ecc: "L" });

    assert.equal(qr.size, qr.version * 4 + 17);
    assert.equal(qr.modules.length, qr.size);
    // Dark module invariant at (4*V + 9, 8) == (size - 8, 8)
    assert.equal(qr.modules[qr.size - 8]?.[8], true);

    // 3 Finder corners (center module at (3,3), (3, size-4), (size-4, 3) is always dark)
    assert.equal(qrAt(qr, 3, 3), true);
    assert.equal(qrAt(qr, 3, qr.size - 4), true);
    assert.equal(qrAt(qr, qr.size - 4, 3), true);

    // Both 15-bit format info copies in the matrix match identically
    const copy1: boolean[] = [];
    for (let i = 0; i <= 5; i++) copy1.push(qr.modules[8]?.[i] === true);
    copy1.push(qr.modules[8]?.[7] === true);
    copy1.push(qr.modules[8]?.[8] === true);
    copy1.push(qr.modules[7]?.[8] === true);
    for (let i = 9; i < 15; i++) copy1.push(qr.modules[14 - i]?.[8] === true);

    const copy2: boolean[] = [];
    for (let i = 0; i < 8; i++) copy2.push(qr.modules[8]?.[qr.size - 1 - i] === true);
    for (let i = 8; i < 15; i++) copy2.push(qr.modules[qr.size - 15 + i]?.[8] === true);
    assert.deepEqual(copy1, copy2, "Both 15-bit BCH format copies must match");

    // End-to-end bit extraction & unmasking recovers the exact UTF-8 URL!
    assert.equal(decodeSingleBlockQrPayload(qr), url);
  });

  it("scales up to multi-block V7+ payloads and emits compact (< 3 KB), XSS-safe SVG markup", () => {
    const longUrl = `https://shem-mishmuel.slaks.net/maamar/chanukah-5676-04?lens=3#layer=${"AbCdEf0123456789-_".repeat(10)}`;
    const matrix = encodeQrMatrix(longUrl);
    assert.ok(matrix.version >= 7);
    assert.equal(matrix.size, matrix.version * 4 + 17);

    // V7+ symmetric 18-bit version info blocks match across the main diagonal
    for (let r = 0; r < 6; r++) {
      for (let d = 0; d < 3; d++) {
        assert.equal(
          qrAt(matrix, matrix.size - 11 + d, r),
          qrAt(matrix, r, matrix.size - 11 + d),
        );
      }
    }

    const pathData = buildQrSvgPath(matrix, 2);
    assert.equal(pathData.viewBoxSize, matrix.size + 4);
    assert.ok(pathData.pathD.startsWith("M"));

    const svg = renderQrSvgMarkup("https://shem-mishmuel.slaks.net/", {
      ariaLabel: 'Scan "Shem MiShmuel" <script>',
      pixelSize: 96,
    });
    assert.ok(svg.length < 2500, `Expected compact SVG, got ${String(svg.length)} chars`);
    assert.equal(svg.includes("<script>"), false);
    assert.ok(svg.includes("&lt;script&gt;"));
    assert.ok(svg.includes('width="96"'));
  });
});

function qrAt(m: QrMatrix, r: number, c: number): boolean {
  return m.modules[r]?.[c] === true;
}
