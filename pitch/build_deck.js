// Builds pitch/Pramaan_Idea_Deck.pptx — run: node pitch/build_deck.js (from repo root)
const path = require("path");
const pptxgen = require("pptxgenjs");
const React = require("react");
const RDS = require("react-dom/server");
const sharp = require("sharp");
const fa = require("react-icons/fa");
const { applyTheme } = require(process.env.PPTX_SKILL_DIR + "/scripts/apply_theme.js");

const OUT = path.join(__dirname, "Pramaan_Idea_Deck.pptx");

const HEX = {
  ink: "0E2A24", paper: "FFFFFF", jadeDark: "1F4A40", mist: "EEF3F0",
  saffron: "E9A23B", jade: "2F7A64", red: "C2473A", sage: "8DB5A5",
  slate: "5B6B67", tint: "F7E3BE",
};
const THEME = {
  name: "Pramaan Ledger",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: HEX.ink, lt1: HEX.paper, dk2: HEX.jadeDark, lt2: HEX.mist,
    accent1: HEX.saffron, accent2: HEX.jade, accent3: HEX.red,
    accent4: HEX.sage, accent5: HEX.slate, accent6: HEX.tint,
    hlink: HEX.jade, folHlink: HEX.slate,
  },
};

async function icon(name, hex) {
  const svg = RDS.renderToStaticMarkup(React.createElement(fa[name], { color: "#" + hex, size: 256 }));
  const buf = await sharp(Buffer.from(svg)).resize(256, 256).png().toBuffer();
  return "image/png;base64," + buf.toString("base64");
}

(async () => {
  const pres = new pptxgen();
  pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
  pres.title = "Pramaan — Every number, proven";
  pres.author = "Shivansh Singh";
  pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
  const C = pres.SchemeColor;
  const S = pres.shapes;

  // ---------- layouts ----------
  pres.defineSlideMaster({
    title: "DARK_TITLE",
    background: { color: C.text1 },
    objects: [
      { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.05, w: 6.6, h: 1.25,
        fontSize: 66, bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    ],
  });
  pres.defineSlideMaster({
    title: "CONTENT",
    background: { color: C.background1 },
    objects: [
      { placeholder: { options: { name: "kicker", type: "body", x: 0.6, y: 0.38, w: 9, h: 0.32,
        fontSize: 12, bold: true, color: C.accent2, charSpacing: 2, margin: 0 }, text: "" } },
      { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.72, w: 12.1, h: 0.8,
        fontSize: 36, bold: true, color: C.text1, valign: "top", align: "left", margin: 0 }, text: "" } },
      { text: { text: "PRAMAAN  ·  Every number, proven.", options: { x: 0.6, y: 7.0, w: 6, h: 0.3,
        fontSize: 10, color: C.accent5, margin: 0 } } },
    ],
    slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.accent5, align: "right" },
  });
  pres.defineSlideMaster({
    title: "DARK_CLOSE",
    background: { color: C.text1 },
    objects: [
      { placeholder: { options: { name: "kicker", type: "body", x: 0.6, y: 0.38, w: 9, h: 0.32,
        fontSize: 12, bold: true, color: C.accent1, charSpacing: 2, margin: 0 }, text: "" } },
      { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.72, w: 12.1, h: 0.8,
        fontSize: 36, bold: true, color: C.background1, valign: "top", align: "left", margin: 0 }, text: "" } },
    ],
    slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.accent4, align: "right" },
  });

  // ---------- helpers ----------
  const T = (s, text, o) => s.addText(text, Object.assign({ isTextBox: true, margin: 0, fontSize: 14, color: C.text1, valign: "top" }, o));
  const R = (s, shape, o) => s.addShape(shape, o);
  const shadow = () => ({ type: "outer", color: "000000", opacity: 0.12, blur: 8, offset: 2, angle: 90 });
  const chip = (s, x, y, text, w) => {
    const width = w || 0.16 + text.length * 0.075;
    R(s, S.ROUNDED_RECTANGLE, { x, y, w: width, h: 0.3, fill: { color: C.accent6 }, rectRadius: 0.15, line: { type: "none" }, objectName: "citation-chip" });
    T(s, text, { x, y, w: width, h: 0.3, fontSize: 11, bold: true, color: C.text1, align: "center", valign: "middle" });
    return width;
  };
  const pill = (s, x, y, w, text, fillC, textC) => {
    R(s, S.ROUNDED_RECTANGLE, { x, y, w, h: 0.32, fill: { color: fillC }, rectRadius: 0.16, line: { type: "none" }, objectName: "status-pill" });
    T(s, text, { x, y, w, h: 0.32, fontSize: 11, bold: true, color: textC, align: "center", valign: "middle" });
  };
  const iconCircle = async (s, x, y, d, name, circleC, iconHex) => {
    R(s, S.OVAL, { x, y, w: d, h: d, fill: { color: circleC }, line: { type: "none" }, objectName: "icon-circle" });
    const pad = d * 0.26;
    s.addImage({ data: await icon(name, iconHex), x: x + pad, y: y + pad, w: d - 2 * pad, h: d - 2 * pad, altText: name.replace(/^Fa/, "") + " icon" });
  };
  const numCircle = (s, x, y, d, n) => {
    R(s, S.OVAL, { x, y, w: d, h: d, fill: { color: C.accent1 }, line: { type: "none" }, objectName: "step-number" });
    T(s, String(n), { x, y, w: d, h: d, fontSize: d > 0.45 ? 18 : 14, bold: true, color: C.text1, align: "center", valign: "middle", fontFace: "Cambria" });
  };
  const card = (s, x, y, w, h, fillC, name) =>
    R(s, S.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fillC || C.background2 }, rectRadius: 0.12, line: { type: "none" }, objectName: name || "card" });
  const content = (sectionTitle, kicker, title) => {
    const s = pres.addSlide({ masterName: "CONTENT", sectionTitle });
    s.addText(kicker, { placeholder: "kicker" });
    s.addText(title, { placeholder: "title" });
    return s;
  };

  // ================= 1. Title =================
  pres.addSection({ title: "Opening" });
  {
    const s = pres.addSlide({ masterName: "DARK_TITLE", sectionTitle: "Opening" });
    await iconCircle(s, 0.8, 1.05, 0.75, "FaCertificate", C.accent1, HEX.ink);
    T(s, "AU BANK HACKATHON  ·  USE CASE 2", { x: 1.75, y: 1.27, w: 5.5, h: 0.32, fontSize: 12, bold: true, color: C.accent4, charSpacing: 2 });
    s.addText("Pramaan", { placeholder: "title" });
    T(s, "प्रमाण  ·  proof", { x: 0.8, y: 3.4, w: 6, h: 0.45, fontSize: 20, color: C.accent1 });
    T(s, [
      { text: "Every number, ", options: { color: C.background1 } },
      { text: "proven.", options: { color: C.accent1 } },
    ], { x: 0.8, y: 3.95, w: 6.6, h: 0.6, fontSize: 30, bold: true, fontFace: "Cambria" });
    T(s, "AI-powered IPO Note & Investment Working Automation", { x: 0.8, y: 4.75, w: 6.6, h: 0.4, fontSize: 18, color: C.background2 });
    T(s, "Reference case: Tonbo Imaging India Ltd  ·  554-page Red Herring Prospectus", { x: 0.8, y: 5.2, w: 6.8, h: 0.35, fontSize: 13, color: C.accent4 });
    T(s, "Shivansh Singh  ·  IIIT Delhi", { x: 0.8, y: 6.35, w: 6, h: 0.35, fontSize: 14, bold: true, color: C.background1 });

    // proof visual: a source page with one highlighted line, feeding a value tile
    R(s, S.ROUNDED_RECTANGLE, { x: 8.35, y: 0.95, w: 4.1, h: 5.4, fill: { color: C.background1 }, rectRadius: 0.1, line: { type: "none" }, shadow: shadow(), objectName: "source-page" });
    T(s, "THE OFFER", { x: 8.75, y: 1.3, w: 3.3, h: 0.3, fontSize: 12, bold: true, color: C.text1, charSpacing: 2 });
    const lines = [3.2, 2.7, 3.3, 2.4, 3.1];
    lines.forEach((w, i) => R(s, S.RECTANGLE, { x: 8.75, y: 1.8 + i * 0.24, w, h: 0.08, fill: { color: "D5DFDA" }, line: { type: "none" }, objectName: "text-line" }));
    R(s, S.RECTANGLE, { x: 8.65, y: 3.1, w: 3.55, h: 0.7, fill: { color: C.accent1 }, line: { type: "none" }, objectName: "highlight" });
    T(s, "Offer for Sale: Up to 12,174,046 Equity Shares of face value of ₹2 each", { x: 8.75, y: 3.14, w: 3.4, h: 0.62, fontSize: 12, bold: true, color: C.text1, valign: "middle" });
    [3.0, 3.25, 2.6, 3.1, 2.2].forEach((w, i) => R(s, S.RECTANGLE, { x: 8.75, y: 4.05 + i * 0.24, w, h: 0.08, fill: { color: "D5DFDA" }, line: { type: "none" }, objectName: "text-line" }));
    chip(s, 8.75, 5.5, "RHP p.84  ·  quote verified ✓", 2.6);
    R(s, S.ROUNDED_RECTANGLE, { x: 7.25, y: 4.3, w: 2.3, h: 0.95, fill: { color: C.text2 }, rectRadius: 0.1, line: { color: HEX.saffron, width: 1.5 }, shadow: shadow(), objectName: "value-tile" });
    T(s, "12,174,046", { x: 7.25, y: 4.35, w: 2.3, h: 0.5, fontSize: 22, bold: true, color: C.background1, align: "center", fontFace: "Cambria" });
    T(s, "shares offered · traced", { x: 7.25, y: 4.83, w: 2.3, h: 0.3, fontSize: 11, color: C.accent1, align: "center" });
    s.addNotes("Pramaan means proof. It drafts the IPO working and the Investment Committee note from public documents, and every number in them is proven: it links back to a highlighted line on a source page. On the right is the pattern you'll see all deck: a real fact from Tonbo's prospectus, page 84, highlighted and verified.");
  }

  // ================= 2. Problem =================
  pres.addSection({ title: "Problem" });
  {
    const s = content("Problem", "THE PROBLEM", "554 pages in, one IC note out, no room for error");
    card(s, 0.6, 1.85, 4.3, 3.3);
    T(s, "What arrives", { x: 0.9, y: 2.05, w: 3.8, h: 0.35, fontSize: 18, bold: true, fontFace: "Cambria" });
    const ins = [
      ["FaFilePdf", "Red Herring Prospectus, 554 pages"],
      ["FaFileSignature", "Anchor allocation filing"],
      ["FaScroll", "Scanned internal investment policy"],
      ["FaChartLine", "Market snapshots: subscription, GMP"],
    ];
    for (let i = 0; i < ins.length; i++) {
      await iconCircle(s, 0.9, 2.55 + i * 0.62, 0.45, ins[i][0], C.text1, HEX.saffron);
      T(s, ins[i][1], { x: 1.5, y: 2.55 + i * 0.62, w: 3.3, h: 0.45, fontSize: 14, valign: "middle" });
    }
    R(s, S.RIGHT_ARROW, { x: 5.2, y: 3.05, w: 2.9, h: 0.75, fill: { color: C.accent4 }, line: { type: "none" }, objectName: "flow-arrow" });
    T(s, "Today: read, re-key, compute and cross-check by hand", { x: 5.2, y: 3.95, w: 2.9, h: 0.7, fontSize: 14, italic: true, color: C.accent5, align: "center" });
    card(s, 8.4, 1.85, 4.3, 3.3);
    T(s, "What must leave", { x: 8.7, y: 2.05, w: 3.8, h: 0.35, fontSize: 18, bold: true, fontFace: "Cambria" });
    const outs = [
      ["FaFileExcel", "IPO Working (Excel)"],
      ["FaFileWord", "Investment Committee Note (Word)"],
      ["FaClipboardCheck", "Every figure defensible before the IC"],
    ];
    for (let i = 0; i < outs.length; i++) {
      await iconCircle(s, 8.7, 2.55 + i * 0.62, 0.45, outs[i][0], C.text1, HEX.saffron);
      T(s, outs[i][1], { x: 9.3, y: 2.55 + i * 0.62, w: 3.3, h: 0.45, fontSize: 14, valign: "middle" });
    }
    const stats = [
      ["554", "pages to read for a single IPO (Tonbo Imaging RHP)"],
      ["7", "mandatory policy checks plus exposure limits, every proposal"],
      ["2 values", "for Tonbo's issue size in public sources: ₹852.18 Cr vs ₹852.09 Cr"],
    ];
    stats.forEach(([n, l], i) => {
      const x = 0.6 + i * 4.1;
      T(s, n, { x, y: 5.3, w: 3.8, h: 0.7, fontSize: 40, bold: true, color: C.text1, fontFace: "Cambria", valign: "middle" });
      T(s, l, { x, y: 6.0, w: 3.8, h: 0.6, fontSize: 14, color: C.accent5 });
    });
    s.addNotes("The DCM team turns a 554-page prospectus, the anchor filing, a scanned policy and market snapshots into an Excel working and an IC note, by hand. Public sources don't even agree: Tonbo's issue size is 852.18 crore in one place and 852.09 in another. One wrong number in front of the Investment Committee is the real risk.");
  }

  // ================= 3. Insight =================
  pres.addSection({ title: "Approach" });
  {
    const s = content("Approach", "OUR INSIGHT", "Other tools let AI answer. Pramaan makes it prove");
    R(s, S.ROUNDED_RECTANGLE, { x: 0.6, y: 1.85, w: 4.3, h: 4.85, fill: { color: C.text1 }, rectRadius: 0.12, line: { type: "none" }, objectName: "rubric-panel" });
    T(s, "70%", { x: 0.95, y: 2.15, w: 3.6, h: 1.2, fontSize: 72, bold: true, color: C.accent1, fontFace: "Cambria" });
    T(s, "of the judging rubric rewards accuracy, traceability and policy compliance", { x: 0.95, y: 3.45, w: 3.6, h: 1.0, fontSize: 16, color: C.background1 });
    [["Extraction accuracy", "20%"], ["Numerical accuracy", "20%"], ["Traceability", "15%"], ["Policy compliance", "15%"]].forEach(([k, v], i) => {
      T(s, k, { x: 0.95, y: 4.7 + i * 0.42, w: 2.7, h: 0.35, fontSize: 14, color: C.accent4 });
      T(s, v, { x: 3.65, y: 4.7 + i * 0.42, w: 0.9, h: 0.35, fontSize: 14, bold: true, color: C.background1, align: "right" });
    });
    const rows = [
      ["FaRobot", "AI reads and writes", "Extracts each field with a verbatim quote and page; drafts narrative only from cited, verified facts."],
      ["FaCogs", "Code checks, computes and decides", "Quote-on-page checks, Decimal arithmetic, and policy rules as code with clause references."],
      ["FaUserCheck", "People approve", "A reviewer verifies or corrects; a different approver signs off; every change is audited."],
    ];
    for (let i = 0; i < rows.length; i++) {
      const y = 1.95 + i * 1.3;
      await iconCircle(s, 5.35, y, 0.8, rows[i][0], C.background2, HEX.ink);
      T(s, rows[i][1], { x: 6.4, y: y + 0.02, w: 6.3, h: 0.4, fontSize: 18, bold: true, fontFace: "Cambria" });
      T(s, rows[i][2], { x: 6.4, y: y + 0.45, w: 6.3, h: 0.7, fontSize: 15, color: C.accent5 });
    }
    R(s, S.ROUNDED_RECTANGLE, { x: 5.35, y: 5.95, w: 7.35, h: 0.75, fill: { color: C.accent6 }, rectRadius: 0.12, line: { type: "none" }, objectName: "principle" });
    T(s, "If a number can't be traced to a page, it doesn't ship.", { x: 5.6, y: 5.95, w: 6.9, h: 0.75, fontSize: 18, bold: true, italic: true, color: C.text1, valign: "middle", fontFace: "Cambria" });
    s.addNotes("Most teams will build chat-with-the-PDF. But 70% of the rubric is accuracy, traceability and policy. So we split the work: the LLM only reads and writes, deterministic code checks, computes and decides, and people approve. The rule: if a number can't be traced to a page, it doesn't ship.");
  }

  // ================= 4. Pipeline =================
  {
    const s = content("Approach", "HOW IT WORKS", "Six steps from PDF to IC note, each one verifiable");
    const steps = [
      ["Ingest & register", "Checksum, owner, version, confidentiality and retrieval time for every file.", "SHA-256 · timestamp"],
      ["Parse & map", "Text with word positions; OCR for scans (English + Hindi); SEBI section map.", "page + word box"],
      ["Extract twice", "Rule-based parser and an LLM with a strict JSON schema; both must quote.", "verbatim quote"],
      ["Verify & reconcile", "Quote-on-page, unit and period checks, arithmetic, source ranking.", "explainable confidence"],
      ["Compute & test", "Decimal metrics, the 7 mandatory policy checks and exposure limits.", "clause reference"],
      ["Draft & review", "Excel working, IC note, exception report; reviewer approves, versions kept.", "audit hash chain"],
    ];
    steps.forEach(([t, d, c], i) => {
      const col = i % 3, row = Math.floor(i / 3);
      const x = 0.6 + col * 4.15, y = 1.85 + row * 2.5;
      card(s, x, y, 3.8, 2.2, C.background2, "step-card");
      numCircle(s, x + 0.25, y + 0.25, 0.5, i + 1);
      T(s, t, { x: x + 0.9, y: y + 0.27, w: 2.8, h: 0.45, fontSize: 18, bold: true, fontFace: "Cambria", valign: "middle" });
      T(s, d, { x: x + 0.25, y: y + 0.9, w: 3.35, h: 0.8, fontSize: 14, color: C.text1 });
      chip(s, x + 0.25, y + 1.72, c);
      if (col < 2) R(s, S.RIGHT_ARROW, { x: x + 3.86, y: y + 0.92, w: 0.24, h: 0.36, fill: { color: C.accent4 }, line: { type: "none" }, objectName: "flow-arrow" });
    });
    s.addNotes("Six steps. Each produces a proof artefact, shown in the chips: a checksum when a file arrives, word positions when it's parsed, a verbatim quote at extraction, an explainable confidence after verification, a clause reference for every policy test, and a hash-chained audit entry at review. The section map is what makes it generalise: fields target SEBI-mandated sections, not Tonbo page numbers.");
  }

  // ================= 5. Verification =================
  {
    const s = content("Approach", "ANTI-HALLUCINATION CORE", "No value is used until it proves where it came from");
    R(s, S.ROUNDED_RECTANGLE, { x: 0.6, y: 1.85, w: 5.6, h: 4.85, fill: { color: C.background1 }, rectRadius: 0.12, line: { color: "D5DFDA", width: 1 }, shadow: shadow(), objectName: "field-card" });
    T(s, "FIELD  ·  OFFER FOR SALE SIZE", { x: 0.95, y: 2.1, w: 5, h: 0.3, fontSize: 12, bold: true, color: C.accent5, charSpacing: 2 });
    R(s, S.RECTANGLE, { x: 0.95, y: 2.5, w: 4.0, h: 0.7, fill: { color: C.accent1 }, line: { type: "none" }, objectName: "highlight" });
    T(s, "12,174,046 shares", { x: 1.1, y: 2.5, w: 3.8, h: 0.7, fontSize: 28, bold: true, fontFace: "Cambria", valign: "middle" });
    T(s, "Unit: shares   ·   Face value: ₹2   ·   Source rank 1 (RHP)", { x: 0.95, y: 3.38, w: 5, h: 0.35, fontSize: 14, color: C.accent5 });
    card(s, 0.95, 3.9, 4.9, 1.05, C.background2, "quote");
    T(s, "“Offer for Sale: Up to 12,174,046 Equity Shares of face value of ₹2 each…”", { x: 1.15, y: 3.98, w: 4.5, h: 0.9, fontSize: 15, italic: true, valign: "middle" });
    chip(s, 0.95, 5.12, "RHP p.84  ·  The Offer", 2.1);
    [["quote ✓", 0.95], ["value ✓", 2.05], ["unit ✓", 3.15]].forEach(([t, x]) => pill(s, x, 5.7, 1.0, t, C.accent2, C.background1));
    T(s, "Confidence: HIGH", { x: 4.3, y: 5.7, w: 1.7, h: 0.32, fontSize: 14, bold: true, color: C.accent2, valign: "middle" });
    T(s, "Click any number in the note to open this page, highlighted.", { x: 0.95, y: 6.15, w: 5.1, h: 0.35, fontSize: 12, italic: true, color: C.accent5 });

    const checks = [
      ["The quote is on the cited page", "Exact match on text pages; fuzzy ≥ 0.95 on OCR'd scans"],
      ["The value is inside the quote", "After normalising lakh/crore, commas, (negatives), ₹ million"],
      ["Unit and period match the table", "Checked against the unit header and column period"],
      ["The arithmetic holds", "Totals add up; anchor shares × price = anchor amount"],
      ["Independent sources agree", "Rule parser vs LLM, and document vs document"],
    ];
    checks.forEach(([t, d], i) => {
      const y = 1.9 + i * 0.8;
      numCircle(s, 6.65, y + 0.05, 0.42, i + 1);
      T(s, t, { x: 7.25, y, w: 5.45, h: 0.35, fontSize: 16, bold: true });
      T(s, d, { x: 7.25, y: y + 0.36, w: 5.45, h: 0.35, fontSize: 14, color: C.accent5 });
    });
    T(s, "Transparent score, shown as “why this confidence?”", { x: 6.65, y: 5.95, w: 6, h: 0.3, fontSize: 13, bold: true, color: C.text1 });
    pill(s, 6.65, 6.33, 1.75, "≥ 0.90  high", C.accent2, C.background1);
    pill(s, 8.55, 6.33, 2.05, "0.70–0.90  review", C.accent1, C.text1);
    pill(s, 10.75, 6.33, 1.95, "< 0.70  exception", C.accent3, C.background1);
    s.addNotes("This is the anti-hallucination core. The LLM must return a verbatim quote and a page. Then five deterministic checks run: is the quote really on that page, is the value inside it, do unit and period match, does the arithmetic hold, and do independent sources agree. The confidence is a transparent sum, and below 0.70 it becomes an exception, not a number. Real example: the offer size from page 84.");
  }

  // ================= 6. Conflicts & time =================
  {
    const s = content("Approach", "CONFLICTS & TIME", "When sources disagree, Pramaan refuses to guess");
    R(s, S.ROUNDED_RECTANGLE, { x: 0.6, y: 1.85, w: 6.0, h: 4.85, fill: { color: C.background1 }, rectRadius: 0.12, line: { color: "D5DFDA", width: 1 }, shadow: shadow(), objectName: "conflict-card" });
    T(s, "Issue size (Tonbo Imaging)", { x: 0.95, y: 2.1, w: 3.8, h: 0.4, fontSize: 18, bold: true, fontFace: "Cambria" });
    pill(s, 4.95, 2.12, 1.35, "CONFLICT", C.accent3, C.background1);
    [["₹852.18 Cr", "Public source A"], ["₹852.09 Cr", "Public source B"]].forEach(([v, src], i) => {
      card(s, 0.95 + i * 2.75, 2.7, 2.55, 1.15, C.background2, "candidate");
      T(s, v, { x: 1.1 + i * 2.75, y: 2.78, w: 2.3, h: 0.55, fontSize: 24, bold: true, fontFace: "Cambria" });
      T(s, src, { x: 1.1 + i * 2.75, y: 3.35, w: 2.3, h: 0.35, fontSize: 13, color: C.accent5 });
    });
    T(s, [
      { text: "No value is auto-picked. ", options: { bold: true } },
      { text: "The reviewer chooses, writes a rationale, and the choice is audited. Every metric that depends on it stays BLOCKED until then.", options: {} },
    ], { x: 0.95, y: 4.1, w: 5.35, h: 1.1, fontSize: 15 });
    T(s, "Also real: subscription reported as 132.81× and 135.9× by different outlets.", { x: 0.95, y: 5.3, w: 5.35, h: 0.7, fontSize: 14, italic: true, color: C.accent5 });

    T(s, "Source hierarchy", { x: 7.0, y: 1.85, w: 5.7, h: 0.4, fontSize: 18, bold: true, fontFace: "Cambria" });
    const ranks = [
      ["1", "Red Herring Prospectus"],
      ["2", "Exchange filings, price-band ads, ratings"],
      ["3", "Anchor allocation filing"],
      ["4", "Investment policy & exposure data"],
      ["5", "Approved, time-stamped market snapshots"],
      ["–", "Previous notes: format only, never evidence"],
    ];
    ranks.forEach(([n, t], i) => {
      const y = 2.35 + i * 0.44;
      R(s, S.ROUNDED_RECTANGLE, { x: 7.0, y, w: 5.7 - i * 0.35, h: 0.36, fill: { color: i === 5 ? C.background2 : C.text1 }, rectRadius: 0.08, line: { type: "none" }, objectName: "rank-bar" });
      T(s, n, { x: 7.1, y, w: 0.35, h: 0.36, fontSize: 14, bold: true, color: i === 5 ? C.accent5 : C.accent1, valign: "middle", align: "center" });
      T(s, t, { x: 7.55, y, w: 5.0 - i * 0.35, h: 0.36, fontSize: 13, color: i === 5 ? C.accent5 : C.background1, valign: "middle" });
    });
    card(s, 7.0, 5.15, 5.7, 1.55, C.accent6, "as-of");
    await iconCircle(s, 7.2, 5.35, 0.55, "FaClock", C.text1, HEX.saffron);
    T(s, [
      { text: "Time-aware. ", options: { bold: true } },
      { text: "The note is as of 14-Oct-2026, 18:00 IST. A snapshot captured 15-Oct, 04:32 IST is from the note's future, so it is rejected and listed as an exception.", options: {} },
    ], { x: 7.95, y: 5.27, w: 4.6, h: 1.35, fontSize: 13, valign: "middle" });
    s.addNotes("Real data disagrees. Tonbo's issue size appears as 852.18 and 852.09 crore. Pramaan marks this CONFLICT with no resolved value. A reviewer picks, with a rationale, and dependent metrics stay blocked until then. Sources are ranked, with the RHP first and previous notes never used as evidence. And it is time-aware: the archived snapshot we found is from 4:32 am on the 15th, after the note's cut-off, so it is rejected automatically.");
  }

  // ================= 7. Policy =================
  {
    const s = content("Approach", "POLICY AS CODE", "Seven policy checks, each cited, none assumed");
    const rowsP = [
      ["IP/EQ/4.2.1", "Credit rating ≥ BBB− with Stable outlook"],
      ["IP/EQ/4.2.2", "Post-issue market cap ≥ ₹2,000 Cr"],
      ["IP/EQ/4.2.3", "Restated PAT > 0 in each of the last 3 FYs"],
      ["IP/EQ/4.2.4", "Post-issue free float ≥ 10%"],
      ["IP/EQ/4.2.5", "Bank holding < 1% of post-issue capital"],
      ["IP/EQ/4.3.1", "Industry / group exposure ≤ ₹50 Cr"],
      ["IP/EQ/5.1.1", "Stop-loss 5% below acquisition price"],
    ];
    const hdr = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text1 }, fontSize: 13 } });
    const tbl = [[hdr("Clause"), hdr("Mandatory check")]].concat(rowsP.map(([c, t], i) => [
      { text: c, options: { bold: true, color: C.accent2, fontSize: 13, fill: { color: i % 2 ? C.background1 : C.background2 } } },
      { text: t, options: { color: C.text1, fontSize: 14, fill: { color: i % 2 ? C.background1 : C.background2 } } },
    ]));
    s.addTable(tbl, { x: 0.6, y: 1.85, w: 6.4, colW: [1.6, 4.8], rowH: 0.42, margin: [0, 0.12, 0, 0.12], valign: "middle", border: { type: "none" }, fontFace: "Calibri" });
    card(s, 0.6, 5.35, 6.4, 1.35, C.accent6, "gating");
    T(s, [
      { text: "Gating: ", options: { bold: true } },
      { text: "a missing, low-confidence or conflicted input turns a rule into MANUAL REVIEW, and the overall conclusion into BLOCKED. No public rating was found for Tonbo, so 4.2.1 can never be assumed to pass. Pramaan never says “invest”.", options: {} },
    ], { x: 0.85, y: 5.42, w: 5.95, h: 1.2, fontSize: 13, valign: "middle" });

    T(s, "Live what-if: rule IP/EQ/4.3.1", { x: 7.5, y: 1.85, w: 5.2, h: 0.4, fontSize: 18, bold: true, fontFace: "Cambria" });
    T(s, "Defence & Aerospace Electronics exposure, limit ₹50 Cr, already used ₹38 Cr", { x: 7.5, y: 2.3, w: 5.2, h: 0.6, fontSize: 14, color: C.accent5 });
    const scale = 5.0 / 60, x0 = 7.5;
    const scen = [
      { y: 3.25, prop: 15, label: "Propose ₹15 Cr", res: "FAIL  ·  ₹53 Cr, ₹3 Cr over", ok: false },
      { y: 4.65, prop: 10, label: "Propose ₹10 Cr", res: "PASS  ·  ₹48 Cr, ₹2 Cr headroom", ok: true },
    ];
    scen.forEach((sc) => {
      T(s, sc.label, { x: x0, y: sc.y, w: 2.5, h: 0.32, fontSize: 14, bold: true });
      R(s, S.RECTANGLE, { x: x0, y: sc.y + 0.42, w: 5.0, h: 0.42, fill: { color: C.background2 }, line: { type: "none" }, objectName: "bar-track" });
      R(s, S.RECTANGLE, { x: x0, y: sc.y + 0.42, w: 38 * scale, h: 0.42, fill: { color: C.text1 }, line: { type: "none" }, objectName: "bar-existing" });
      R(s, S.RECTANGLE, { x: x0 + 38 * scale, y: sc.y + 0.42, w: sc.prop * scale, h: 0.42, fill: { color: sc.ok ? C.accent2 : C.accent3 }, line: { type: "none" }, objectName: "bar-proposed" });
      T(s, "₹38 Cr existing", { x: x0 + 0.1, y: sc.y + 0.42, w: 2.5, h: 0.42, fontSize: 12, color: C.background1, valign: "middle" });
      R(s, S.LINE, { x: x0 + 50 * scale, y: sc.y + 0.3, w: 0, h: 0.66, line: { color: HEX.saffron, width: 2.5 }, objectName: "limit-line" });
      pill(s, x0, sc.y + 0.95, sc.ok ? 3.1 : 2.8, sc.res, sc.ok ? C.accent2 : C.accent3, C.background1);
    });
    T(s, "Limit ₹50 Cr", { x: x0 + 50 * scale - 0.6, y: 3.0, w: 1.2, h: 0.25, fontSize: 11, bold: true, color: C.text1, align: "center" });
    T(s, "Policy and exposure figures are synthetic and watermarked; all Tonbo data is public.", { x: 7.5, y: 6.2, w: 5.2, h: 0.5, fontSize: 12, italic: true, color: C.accent5 });
    s.addNotes("The seven mandatory checks are encoded as rules with clause references, from a scanned policy we OCR. Gating: if any input is missing or uncertain, the rule goes to manual review and the conclusion is BLOCKED. Tonbo has no public credit rating, so rule 4.2.1 can never silently pass. On the right is the live what-if: 38 crore already in defence electronics; proposing 15 breaks the 50 crore limit, 10 passes with 2 crore headroom. The bank's figures are synthetic and labelled so.");
  }

  // ================= 8. Outputs =================
  pres.addSection({ title: "Trust" });
  {
    const s = content("Trust", "WHAT YOU GET", "Drafts a banker can open, check and sign off");
    const tiles = [
      ["FaFileExcel", "IPO Working (.xlsx)", "Live Excel formulas, not pasted numbers. Colour legend for extracted, formula, AI text and N/A; each input cell carries its source page."],
      ["FaFileWord", "IC Note (.docx / .pdf)", "Every line tagged EXTRACTED, CALCULATED or AI NARRATIVE, with footnotes such as “RHP p.405”."],
      ["FaExclamationTriangle", "Exception Report", "Missing fields, conflicts, stale data, low confidence and policy breaches, each with severity and resolution."],
      ["FaHistory", "Audit Trail", "Original and revised value, reviewer, rationale, timestamp and version for every change."],
    ];
    for (let i = 0; i < tiles.length; i++) {
      const x = 0.6 + (i % 2) * 6.15, y = 1.85 + Math.floor(i / 2) * 2.15;
      card(s, x, y, 5.95, 1.95, C.background2, "output-tile");
      await iconCircle(s, x + 0.3, y + 0.3, 0.75, tiles[i][0], C.text1, HEX.saffron);
      T(s, tiles[i][1], { x: x + 1.3, y: y + 0.3, w: 4.4, h: 0.42, fontSize: 19, bold: true, fontFace: "Cambria" });
      T(s, tiles[i][2], { x: x + 1.3, y: y + 0.78, w: 4.45, h: 1.05, fontSize: 14, color: C.text1 });
    }
    R(s, S.ROUNDED_RECTANGLE, { x: 0.6, y: 6.15, w: 12.1, h: 0.62, fill: { color: C.text1 }, rectRadius: 0.1, line: { type: "none" }, objectName: "guardrail" });
    T(s, [
      { text: "AI narrative guardrail:  ", options: { bold: true, color: C.accent1 } },
      { text: "the model writes placeholders, the engine fills every number, a critic rejects uncited sentences.", options: { color: C.background1 } },
    ], { x: 0.85, y: 6.15, w: 11.7, h: 0.62, fontSize: 14, valign: "middle" });
    s.addNotes("Four outputs. The Excel working uses real formulas, so a judge can change an input and watch it recalculate. The IC note tags every line as extracted, calculated or AI narrative, with page footnotes. An exception report lists everything a human must look at, and an audit trail records every change. The LLM never types a number: it writes placeholders, and a critic rejects uncited sentences.");
  }

  // ================= 9. Governance =================
  {
    const s = content("Trust", "BUILT FOR A BANK", "Auditable by design, deployable on-premises");
    T(s, "Review workflow", { x: 0.6, y: 1.85, w: 6, h: 0.4, fontSize: 18, bold: true, fontFace: "Cambria" });
    ["Draft", "In review", "Changes", "Approved"].forEach((t, i) => {
      R(s, S.CHEVRON, { x: 0.6 + i * 1.5, y: 2.35, w: 1.6, h: 0.6, fill: { color: i === 3 ? C.accent2 : C.text1 }, line: { type: "none" }, objectName: "workflow-step" });
      T(s, t, { x: 0.85 + i * 1.5, y: 2.35, w: 1.15, h: 0.6, fontSize: 13, bold: true, color: C.background1, align: "center", valign: "middle" });
    });
    const gov = [
      ["FaUserShield", "Maker-checker", "Whoever corrects a value cannot approve the output it feeds."],
      ["FaLink", "Tamper-evident audit", "Every state change is SHA-256 hash-chained; one click checks the whole chain."],
      ["FaLock", "Confidentiality", "Internal exposure and policy figures are masked for viewers."],
    ];
    for (let i = 0; i < gov.length; i++) {
      const y = 3.3 + i * 1.12;
      await iconCircle(s, 0.6, y, 0.7, gov[i][0], C.background2, HEX.ink);
      T(s, gov[i][1], { x: 1.5, y, w: 5.0, h: 0.36, fontSize: 16, bold: true });
      T(s, gov[i][2], { x: 1.5, y: y + 0.38, w: 5.0, h: 0.6, fontSize: 14, color: C.accent5 });
    }

    card(s, 7.1, 1.85, 5.6, 4.85, C.background2, "provider-panel");
    T(s, "Provider-switchable AI", { x: 7.4, y: 2.05, w: 5.0, h: 0.4, fontSize: 18, bold: true, fontFace: "Cambria" });
    const prov = [
      ["FaCloud", "Gemini API", "Submission and demo"],
      ["FaServer", "Local open-weight models", "On-prem via Ollama, 8 GB GPU"],
    ];
    for (let i = 0; i < prov.length; i++) {
      const y = 2.65 + i * 1.05;
      card(s, 7.4, y, 5.0, 0.85, C.background1, "provider");
      await iconCircle(s, 7.55, y + 0.13, 0.6, prov[i][0], C.text1, HEX.saffron);
      T(s, prov[i][1], { x: 8.35, y: y + 0.1, w: 3.9, h: 0.35, fontSize: 16, bold: true });
      T(s, prov[i][2], { x: 8.35, y: y + 0.45, w: 3.9, h: 0.3, fontSize: 13, color: C.accent5 });
    }
    T(s, "The model is configuration, not code. Both are scored on the same hand-verified ground truth, so the bank can keep documents inside its network.", { x: 7.4, y: 4.85, w: 5.0, h: 0.9, fontSize: 14 });
    T(s, "FastAPI · SQLite · PyMuPDF · Tesseract · React · openpyxl · docxtpl", { x: 7.4, y: 5.95, w: 5.0, h: 0.55, fontSize: 12, color: C.accent5 });
    s.addNotes("Built for a bank. Outputs move through a review workflow with maker-checker. Every state change is hash-chained, so the audit log is tamper-evident and verifiable in one click. Confidential figures are masked. And the AI is provider-switchable: Gemini for the submission, or local open-weight models on-prem, both scored on the same ground truth.");
  }

  // ================= 10. Proof & close =================
  pres.addSection({ title: "Proof" });
  {
    const s = pres.addSlide({ masterName: "DARK_CLOSE", sectionTitle: "Proof" });
    s.addText("PROOF, NOT PROMISES", { placeholder: "kicker" });
    s.addText("We grade ourselves on your rubric", { placeholder: "title" });
    const H = (t) => ({ text: t, options: { bold: true, color: C.text1, fill: { color: C.accent1 }, fontSize: 13 } });
    const rowsS = [
      ["Extraction", "≥ 95%", "Against ~80 hand-verified fields"],
      ["Numerical", "100%", "Engine vs independent Excel recalculation"],
      ["Traceability", "100%", "Facts whose quote verifies on the page"],
      ["Policy", "All rules", "Every breach or gap raises an exception"],
      ["Completeness", "≥ 90%", "IC note sections populated"],
      ["Productivity", "≥ 60%", "Timed: upload to first full draft"],
    ];
    const tbl = [[H("Rubric item"), H("Target"), H("How we measure")]].concat(rowsS.map((r, i) => r.map((t, j) => ({
      text: t, options: { color: j === 1 ? C.accent1 : C.background1, bold: j !== 2, fontSize: 14, fill: { color: i % 2 ? C.text1 : C.text2 } },
    }))));
    s.addTable(tbl, { x: 0.6, y: 1.85, w: 7.3, colW: [1.75, 1.25, 4.3], rowH: 0.5, margin: [0, 0.12, 0, 0.12], valign: "middle", border: { type: "none" }, fontFace: "Calibri" });
    T(s, "Live scorecard in the app, on Tonbo and on a second SME IPO: nothing hard-coded.", { x: 0.6, y: 5.55, w: 7.3, h: 0.6, fontSize: 14, color: C.accent4 });

    T(s, "Already built and tested", { x: 8.5, y: 1.85, w: 4.2, h: 0.4, fontSize: 18, bold: true, color: C.background1, fontFace: "Cambria" });
    const built = [
      ["36 s", "to parse all 554 pages of the real Tonbo RHP"],
      ["30 / 32", "prospectus sections mapped automatically"],
      ["119", "automated tests passing, including a tamper-evident audit chain"],
    ];
    built.forEach(([n, l], i) => {
      const y = 2.4 + i * 1.05;
      T(s, n, { x: 8.5, y, w: 1.9, h: 0.8, fontSize: 34, bold: true, color: C.accent1, fontFace: "Cambria", valign: "middle" });
      T(s, l, { x: 10.45, y, w: 2.25, h: 0.8, fontSize: 13, color: C.background1, valign: "middle" });
    });
    T(s, "Decision support, never decision making.", { x: 0.6, y: 6.4, w: 12.1, h: 0.5, fontSize: 22, bold: true, italic: true, color: C.accent1, fontFace: "Cambria", align: "center" });
    s.addNotes("We measure ourselves against the judges' own rubric, with a scorecard that runs in the app on Tonbo and on a second SME IPO. These are targets with a stated method. What is already real: the 554-page prospectus parses in 36 seconds, 30 of 32 sections are mapped automatically, and 119 automated tests pass. Pramaan is decision support, never decision making.");
  }

  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
