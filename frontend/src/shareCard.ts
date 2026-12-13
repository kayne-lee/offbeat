import type { Day, StagesResponse } from "./api";
import { fmtH, fmtLong, fmtNum, isNum, zone, ZONE_NAME, type Zone } from "./format";

const W = 1200;
const H = 630;
const DPR = 2;

const ZONE_COLOR: Record<Zone, string> = {
  green: "#30d158",
  yellow: "#ffb340",
  red: "#ff6961",
};

const STAGE_ORDER = ["deep", "rem", "light", "wake"] as const;
const STAGE_COLOR: Record<(typeof STAGE_ORDER)[number], string> = {
  wake: "#ff9f0a",
  rem: "#5ac8fa",
  light: "#3478f6",
  deep: "#5856d6",
};
const STAGE_LABEL: Record<(typeof STAGE_ORDER)[number], string> = {
  wake: "Wake",
  rem: "REM",
  light: "Light",
  deep: "Deep",
};

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

function fmtMin(m: number): string {
  const total = Math.round(m);
  const h = Math.floor(total / 60);
  const rem = total % 60;
  return h > 0 ? `${h}h ${String(rem).padStart(2, "0")}m` : `${rem}m`;
}

/**
 * Renders and downloads a high-DPI, privacy-safe daily summary PNG card.
 * Contains only the day's formatted date, aggregate metrics, hypnogram bar, and Offbeat watermark —
 * zero local file paths, database names, device IDs, or personal identifiers.
 */
export async function exportShareCard(day: Day, stages: StagesResponse | null): Promise<void> {
  const canvas = document.createElement("canvas");
  canvas.width = W * DPR;
  canvas.height = H * DPR;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Canvas 2D context unavailable");

  ctx.scale(DPR, DPR);

  const z = zone(day.recovery);
  const accent = z ? ZONE_COLOR[z] : "#3d8fd4";
  const sans = '"DM Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif';
  const mono = '"Google Sans Code", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

  // Background gradient
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#0d0f14");
  bg.addColorStop(1, "#141821");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Subtle zone-tinted ambient glow
  const glow = ctx.createRadialGradient(220, 120, 20, 220, 120, 560);
  glow.addColorStop(0, `${accent}26`);
  glow.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, H);

  // Outer card frame
  const pad = 48;
  roundRect(ctx, pad, pad, W - pad * 2, H - pad * 2, 28);
  ctx.fillStyle = "rgba(255, 255, 255, 0.035)";
  ctx.fill();
  ctx.strokeStyle = "rgba(255, 255, 255, 0.1)";
  ctx.lineWidth = 1.5;
  ctx.stroke();

  // Header: date + recovery zone pill
  const innerX = pad + 44;
  const innerW = W - (pad + 44) * 2;
  let curY = pad + 56;

  ctx.fillStyle = "#f6f7f9";
  ctx.font = `500 32px ${sans}`;
  ctx.fillText(fmtLong(day.date), innerX, curY);

  if (z) {
    const pillText = ZONE_NAME[z].toUpperCase();
    ctx.font = `600 14px ${mono}`;
    const pillW = ctx.measureText(pillText).width + 38;
    const pillX = innerX + innerW - pillW;
    const pillY = curY - 24;
    roundRect(ctx, pillX, pillY, pillW, 32, 16);
    ctx.fillStyle = `${accent}24`;
    ctx.fill();
    ctx.strokeStyle = `${accent}66`;
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(pillX + 16, pillY + 16, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = accent;
    ctx.fill();

    ctx.fillStyle = accent;
    ctx.fillText(pillText, pillX + 27, pillY + 21);
  }

  // Divider
  curY += 28;
  ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(innerX, curY);
  ctx.lineTo(innerX + innerW, curY);
  ctx.stroke();

  // 4 primary stats: Recovery, Sleep, HRV, Strain
  curY += 34;
  const stats = [
    {
      label: "RECOVERY",
      value: isNum(day.recovery) ? `${day.recovery}` : "-",
      unit: isNum(day.recovery) ? "%" : "",
      sub: z ? ZONE_NAME[z] : "—",
      accentColor: accent,
    },
    {
      label: "SLEEP",
      value: isNum(day.asleep_h) ? fmtH(day.asleep_h) : "-",
      unit: "",
      sub: isNum(day.sleep_perf) ? `${day.sleep_perf}% of need` : day.sleep_start && day.sleep_end ? `${day.sleep_start}–${day.sleep_end}` : "—",
      accentColor: null,
    },
    {
      label: "HRV",
      value: isNum(day.hrv_ms) ? fmtNum(day.hrv_ms) : "-",
      unit: isNum(day.hrv_ms) ? "ms" : "",
      sub: isNum(day.resting_hr) ? `RHR ${fmtNum(day.resting_hr)} bpm` : "—",
      accentColor: null,
    },
    {
      label: "STRAIN",
      value: isNum(day.strain) ? fmtNum(day.strain, 1) : "-",
      unit: "",
      sub: isNum(day.max_hr) ? `max ${fmtNum(day.max_hr)} bpm` : "—",
      accentColor: null,
    },
  ];

  const colGap = 20;
  const colW = (innerW - colGap * 3) / 4;
  const cardH = 166;

  stats.forEach((s, idx) => {
    const cx = innerX + idx * (colW + colGap);
    roundRect(ctx, cx, curY, colW, cardH, 18);
    ctx.fillStyle = "rgba(255, 255, 255, 0.04)";
    ctx.fill();
    ctx.strokeStyle = s.accentColor ? `${s.accentColor}44` : "rgba(255, 255, 255, 0.07)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Label
    ctx.fillStyle = "#969ca8";
    ctx.font = `500 13px ${mono}`;
    ctx.fillText(s.label, cx + 22, curY + 34);

    // Value + unit
    const maxTextW = colW - 44;
    ctx.fillStyle = s.accentColor ?? "#f6f7f9";
    ctx.font = `500 48px ${sans}`;
    if (s.unit) {
      const vw = Math.min(ctx.measureText(s.value).width, maxTextW - 36);
      ctx.fillText(s.value, cx + 22, curY + 102, vw);
      ctx.fillStyle = "#969ca8";
      ctx.font = `400 22px ${sans}`;
      ctx.fillText(s.unit, cx + 26 + vw, curY + 100, maxTextW - vw - 4);
    } else {
      ctx.fillText(s.value, cx + 22, curY + 102, maxTextW);
    }

    // Sub
    ctx.fillStyle = "#969ca8";
    ctx.font = `400 14px ${mono}`;
    ctx.fillText(s.sub, cx + 22, curY + 140, maxTextW);
  });

  // Hypnogram / sleep stages bar section
  curY += cardH + 34;
  const hasEpochs = !!stages?.available && stages.epochs.length > 0;
  const totals = stages?.available && stages.totals_min
    ? stages.totals_min
    : isNum(day.wake_min) || isNum(day.light_min) || isNum(day.deep_min) || isNum(day.rem_min)
      ? {
          wake: day.wake_min ?? 0,
          light: day.light_min ?? 0,
          deep: day.deep_min ?? 0,
          rem: day.rem_min ?? 0,
        }
      : null;

  if (hasEpochs || totals) {
    ctx.fillStyle = "#969ca8";
    ctx.font = `500 13px ${mono}`;
    ctx.fillText("SLEEP STAGES", innerX, curY);

    const barY = curY + 16;
    const barH = 34;
    ctx.save();
    roundRect(ctx, innerX, barY, innerW, barH, 10);
    ctx.clip();
    ctx.fillStyle = "rgba(255, 255, 255, 0.06)";
    ctx.fillRect(innerX, barY, innerW, barH);

    if (hasEpochs && stages) {
      const epochs = stages.epochs;
      const epochS = stages.epoch_seconds || 30;
      const t0 = stages.sleep_start ?? epochs[0].t;
      const t1 = stages.sleep_end ?? (epochs[epochs.length - 1].t + epochS);
      const span = Math.max(1, t1 - t0);
      for (const e of epochs) {
        const ex = innerX + ((e.t - t0) / span) * innerW;
        const ew = Math.max(1.5, (epochS / span) * innerW + 0.5);
        ctx.fillStyle = STAGE_COLOR[e.stage];
        ctx.fillRect(ex, barY, ew, barH);
      }
    } else if (totals) {
      const sum = STAGE_ORDER.reduce((a, k) => a + (totals[k] || 0), 0);
      if (sum > 0) {
        let sx = innerX;
        for (const k of STAGE_ORDER) {
          const sw = ((totals[k] || 0) / sum) * innerW;
          if (sw > 0.5) {
            ctx.fillStyle = STAGE_COLOR[k];
            ctx.fillRect(sx, barY, sw, barH);
            sx += sw;
          }
        }
      }
    }
    ctx.restore();

    if (totals) {
      const sum = STAGE_ORDER.reduce((a, k) => a + (totals[k] || 0), 0);
      let lx = innerX;
      const ly = barY + barH + 28;
      ctx.font = `400 14px ${mono}`;
      for (const k of STAGE_ORDER) {
        const val = totals[k] || 0;
        const pct = sum > 0 ? Math.round((val / sum) * 100) : 0;
        roundRect(ctx, lx, ly - 10, 10, 10, 3);
        ctx.fillStyle = STAGE_COLOR[k];
        ctx.fill();
        ctx.fillStyle = "#dadada";
        const text = `${STAGE_LABEL[k]} ${fmtMin(val)} (${pct}%)`;
        ctx.fillText(text, lx + 16, ly);
        lx += ctx.measureText(text).width + 42;
      }
    }
  }

  // Footer watermark (Offbeat mark + wordmark)
  const footY = H - pad - 28;
  roundRect(ctx, innerX, footY - 20, 24, 24, 6);
  ctx.fillStyle = "#f6f7f9";
  ctx.fill();

  ctx.save();
  ctx.translate(innerX, footY - 20);
  ctx.strokeStyle = "#0d0f14";
  ctx.lineWidth = 2;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(4, 13);
  ctx.lineTo(8, 13);
  ctx.lineTo(10.5, 7);
  ctx.lineTo(13.5, 17);
  ctx.lineTo(16, 13);
  ctx.lineTo(20, 13);
  ctx.stroke();
  ctx.restore();

  ctx.fillStyle = "#f6f7f9";
  ctx.font = `500 20px ${sans}`;
  ctx.fillText("offbeat", innerX + 34, footY - 1);

  const tag = "local · on-device";
  ctx.fillStyle = "#808694";
  ctx.font = `400 14px ${mono}`;
  const tagW = ctx.measureText(tag).width;
  ctx.fillText(tag, innerX + innerW - tagW, footY - 2);

  // Trigger download
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
  if (!blob) throw new Error("Failed to encode PNG");
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `offbeat-${day.date}.png`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
