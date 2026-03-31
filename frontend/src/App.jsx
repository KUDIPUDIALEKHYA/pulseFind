import { useState, useEffect, useRef, useCallback } from "react";

const host = import.meta.env.VITE_API_HOST || "http://localhost:8000";
const WS  = host.replace("http", "ws") + "/ws";
const API = host;

// ── Palette ──────────────────────────────────────────────
const P = {
  bg:     "#040d1a",
  surf:   "#081422",
  card:   "#0d1f35",
  border: "#1a3050",
  green:  "#00e676",
  amber:  "#ffab00",
  red:    "#ff3d3d",
  blue:   "#4fc3f7",
  txt1:   "#e8f4ff",
  txt2:   "#7a9cc0",
  txt3:   "#3a5570",
};

const PRI = {
  CRITICAL: { c: P.red,   bg: "#3d000022", label: "CRITICAL"  },
  SERIOUS:  { c: P.amber, bg: "#3d250022", label: "SERIOUS"   },
  STABLE:   { c: P.green, bg: "#00261122", label: "STABLE"    },
  CLEAR:    { c: P.txt3,  bg: "transparent", label: "CLEAR"   },
};

// ── Waveform canvas ───────────────────────────────────────
function Wave({ data, color, h = 72 }) {
  const ref = useRef(null);
  useEffect(() => {
    const c = ref.current; if (!c || !data?.length) return;
    const ctx = c.getContext("2d");
    const W = c.width, H = c.height;
    ctx.clearRect(0, 0, W, H);
    ctx.strokeStyle = P.border; ctx.lineWidth = 0.5;
    for (let i = 0.25; i < 1; i += 0.25) {
      ctx.beginPath(); ctx.moveTo(0, H*i); ctx.lineTo(W, H*i); ctx.stroke();
    }
    ctx.strokeStyle = P.txt3; ctx.lineWidth = 0.8;
    ctx.beginPath(); ctx.moveTo(0, H/2); ctx.lineTo(W, H/2); ctx.stroke();

    const pts = data.slice(-W);
    const mn = Math.min(...pts), mx = Math.max(...pts);
    const rng = Math.max(mx - mn, 0.1);
    ctx.strokeStyle = color; ctx.lineWidth = 2;
    ctx.shadowColor = color; ctx.shadowBlur = 6;
    ctx.beginPath();
    pts.forEach((v, i) => {
      const x = (i / (pts.length - 1)) * W;
      const y = H - ((v - mn) / rng) * H * 0.85 - H * 0.075;
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke(); ctx.shadowBlur = 0;
  }, [data, color, h]);
  return <canvas ref={ref} width={600} height={h}
    style={{ width:"100%", height:h, display:"block" }}/>;
}

// ── Rubble cross-section visualizer ──────────────────────
function RubbleMap({ depth_m, distance_m, confidence, presence,
                     signal_pct, priority }) {
  const canvasRef = useRef(null);
  const animRef   = useRef(null);
  const frameRef  = useRef(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width, H = canvas.height;

    // Clamp depth for display (0 = surface, max = bottom)
    const MAX_DEPTH_M = 5.0;
    const depthFrac   = Math.min((depth_m || 0) / MAX_DEPTH_M, 1.0);

    // Survivor pixel position
    // Horizontal: centered with slight wobble
    // Vertical: depth fraction of the rubble zone (top 15% is surface)
    const SURF_Y  = H * 0.12;   // top of rubble
    const BOT_Y   = H * 0.90;   // bottom of canvas
    const survX   = W * 0.50 + Math.sin(frameRef.current * 0.03) * 4;
    const survY   = SURF_Y + depthFrac * (BOT_Y - SURF_Y);

    const draw = () => {
      frameRef.current++;
      ctx.clearRect(0, 0, W, H);

      // ── Sky / surface ──────────────────────────────────
      ctx.fillStyle = "#050f1e";
      ctx.fillRect(0, 0, W, SURF_Y);

      // Ground surface line
      ctx.strokeStyle = "#2a4060";
      ctx.lineWidth = 1.5;
      ctx.setLineDash([6, 4]);
      ctx.beginPath(); ctx.moveTo(0, SURF_Y); ctx.lineTo(W, SURF_Y);
      ctx.stroke(); ctx.setLineDash([]);

      // ── Rubble layers ──────────────────────────────────
      // Layer 1: broken concrete (top third)
      const l1h = (BOT_Y - SURF_Y) * 0.35;
      ctx.fillStyle = "#1a2a3a";
      ctx.fillRect(0, SURF_Y, W, l1h);

      // Layer 2: compressed debris
      ctx.fillStyle = "#162030";
      ctx.fillRect(0, SURF_Y + l1h, W, (BOT_Y - SURF_Y) * 0.35);

      // Layer 3: base rubble
      ctx.fillStyle = "#101828";
      ctx.fillRect(0, SURF_Y + l1h + (BOT_Y - SURF_Y)*0.35,
                   W, (BOT_Y - SURF_Y) * 0.30 + 20);

      // ── Rock / debris texture ─────────────────────────
      const rocks = [
        [40,  SURF_Y+18,  55, 22], [110, SURF_Y+8,  70, 18],
        [200, SURF_Y+20,  40, 16], [270, SURF_Y+10,  90, 25],
        [380, SURF_Y+15,  60, 20], [460, SURF_Y+5,   45, 15],
        [520, SURF_Y+22,  65, 18], [600, SURF_Y+12,  55, 22],
        [30,  SURF_Y+55,  80, 20], [150, SURF_Y+50,  55, 18],
        [240, SURF_Y+60,  70, 22], [350, SURF_Y+48,  85, 24],
        [480, SURF_Y+58,  60, 18], [580, SURF_Y+52,  70, 20],
        [60,  SURF_Y+95,  50, 16], [170, SURF_Y+100, 75, 22],
        [310, SURF_Y+90,  60, 18], [420, SURF_Y+98,  80, 20],
        [540, SURF_Y+88,  55, 16], [20,  SURF_Y+145, 70, 22],
        [140, SURF_Y+150, 60, 18], [260, SURF_Y+140, 80, 24],
        [400, SURF_Y+148, 65, 20], [510, SURF_Y+138, 75, 22],
        [620, SURF_Y+145, 50, 16],
      ];

      rocks.forEach(([x, y, w, h]) => {
        const shade = 0.12 + Math.random() * 0.05;
        ctx.fillStyle = `rgba(50,80,110,${shade})`;
        ctx.beginPath();
        ctx.ellipse(x + w/2, y + h/2, w/2, h/2, 0.3, 0, Math.PI*2);
        ctx.fill();
        ctx.strokeStyle = `rgba(40,65,90,0.4)`;
        ctx.lineWidth = 0.5;
        ctx.stroke();
      });

      // ── WiFi signal rings from ESP32s ─────────────────
      if (presence) {
        const f    = frameRef.current;
        const esp1 = { x: 30, y: SURF_Y - 8 };   // TX
        const esp2 = { x: W - 30, y: SURF_Y - 8 }; // RX

        [esp1, esp2].forEach((esp, idx) => {
          for (let ring = 0; ring < 3; ring++) {
            const phase  = (f * 0.04 + ring * 0.5 + idx * 0.25) % 1;
            const radius = phase * 90 + 10;
            const alpha  = Math.max(0, (1 - phase) * 0.35);
            ctx.strokeStyle = `rgba(0,180,100,${alpha})`;
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.arc(esp.x, esp.y, radius, 0, Math.PI);
            ctx.stroke();
          }
        });

        // Signal path lines (TX → survivor → RX)
        const sigAlpha = 0.15 + 0.1 * Math.sin(f * 0.08);
        ctx.strokeStyle = `rgba(0,200,120,${sigAlpha})`;
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 6]);
        ctx.beginPath();
        ctx.moveTo(esp1.x, esp1.y);
        ctx.lineTo(survX, survY);
        ctx.lineTo(esp2.x, esp2.y);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      // ── Depth ruler ───────────────────────────────────
      ctx.strokeStyle = P.txt3; ctx.lineWidth = 0.5;
      ctx.beginPath(); ctx.moveTo(W - 22, SURF_Y);
      ctx.lineTo(W - 22, BOT_Y); ctx.stroke();
      for (let d = 0; d <= MAX_DEPTH_M; d += 1) {
        const y = SURF_Y + (d / MAX_DEPTH_M) * (BOT_Y - SURF_Y);
        ctx.strokeStyle = P.txt3;
        ctx.beginPath(); ctx.moveTo(W-28, y); ctx.lineTo(W-18, y); ctx.stroke();
        ctx.fillStyle = P.txt3; ctx.font = "10px system-ui";
        ctx.textAlign = "right";
        ctx.fillText(`${d}m`, W - 32, y + 4);
      }

      // ── Depth indicator line ──────────────────────────
      if (depth_m > 0.1) {
        ctx.strokeStyle = `rgba(255,171,0,0.4)`;
        ctx.lineWidth = 0.8;
        ctx.setLineDash([3, 5]);
        ctx.beginPath();
        ctx.moveTo(0, survY); ctx.lineTo(W - 32, survY);
        ctx.stroke(); ctx.setLineDash([]);
      }

      // ── Survivor dot ─────────────────────────────────
      if (presence) {
        const pulseR = 6 + 3 * Math.sin(frameRef.current * 0.12);
        const col    = PRI[priority]?.c || P.green;

        // Outer glow
        for (let r = 24; r > 0; r -= 4) {
          const a = (1 - r/24) * 0.25 * (confidence || 0.5);
          ctx.fillStyle = `rgba(0,230,118,${a})`;
          ctx.beginPath(); ctx.arc(survX, survY, r, 0, Math.PI*2); ctx.fill();
        }
        // Core dot
        ctx.fillStyle = col;
        ctx.beginPath(); ctx.arc(survX, survY, pulseR, 0, Math.PI*2); ctx.fill();
        // White centre
        ctx.fillStyle = "rgba(255,255,255,0.9)";
        ctx.beginPath(); ctx.arc(survX, survY, 3, 0, Math.PI*2); ctx.fill();

        // Label
        ctx.fillStyle = col;
        ctx.font = "bold 11px system-ui";
        ctx.textAlign = "center";
        const label = depth_m > 0.05
          ? `~${depth_m.toFixed(1)}m deep`
          : "near surface";
        const lx = survX + (survX > W/2 ? -50 : 50);
        ctx.fillText(label, lx, survY - 14);
        ctx.fillStyle = P.txt2;
        ctx.font = "10px system-ui";
        ctx.fillText(`conf ${Math.round((confidence||0)*100)}%`,
                     lx, survY + 0);
      }

      // ── ESP32 markers ─────────────────────────────────
      const drawESP = (x, y, label) => {
        ctx.fillStyle = "#1a3a5c";
        ctx.strokeStyle = P.blue;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(x - 16, y - 10, 32, 20, 4);
        ctx.fill(); ctx.stroke();
        ctx.fillStyle = P.blue;
        ctx.font = "bold 9px system-ui";
        ctx.textAlign = "center";
        ctx.fillText(label, x, y + 4);
      };
      drawESP(30, SURF_Y - 8, "TX");
      drawESP(W - 30, SURF_Y - 8, "RX");

      // ── Signal strength bar ───────────────────────────
      const barW  = 140;
      const barX  = (W - barW) / 2;
      const barY  = SURF_Y - 26;
      const fillW = (signal_pct || 0) / 100 * barW;
      ctx.fillStyle = P.card;
      ctx.beginPath(); ctx.roundRect(barX, barY, barW, 8, 4); ctx.fill();
      ctx.fillStyle = signal_pct > 60 ? P.green
                    : signal_pct > 30 ? P.amber : P.red;
      if (fillW > 0) {
        ctx.beginPath(); ctx.roundRect(barX, barY, fillW, 8, 4); ctx.fill();
      }
      ctx.fillStyle = P.txt2; ctx.font = "9px system-ui";
      ctx.textAlign = "center";
      ctx.fillText(`Signal ${Math.round(signal_pct||0)}%`,
                   W/2, barY - 4);

      // ── Surface label ─────────────────────────────────
      ctx.fillStyle = P.txt3; ctx.font = "10px system-ui";
      ctx.textAlign = "left";
      ctx.fillText("Surface", 8, SURF_Y - 4);

      animRef.current = requestAnimationFrame(draw);
    };

    animRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(animRef.current);
  }, [depth_m, distance_m, confidence, presence, signal_pct, priority]);

  return (
    <canvas ref={canvasRef} width={660} height={340}
      style={{ width:"100%", height:340, display:"block",
               borderRadius:10, background:P.bg }}/>
  );
}

// ── Confidence ring ───────────────────────────────────────
function Ring({ val, size=72, color }) {
  const r    = (size-8)/2;
  const circ = 2*Math.PI*r;
  const dash = circ * Math.min(Math.max(val,0),1);
  return (
    <svg width={size} height={size}
         style={{ transform:"rotate(-90deg)", flexShrink:0 }}>
      <circle cx={size/2} cy={size/2} r={r}
        fill="none" stroke={P.border} strokeWidth={4}/>
      <circle cx={size/2} cy={size/2} r={r}
        fill="none" stroke={color} strokeWidth={4}
        strokeDasharray={`${dash} ${circ}`} strokeLinecap="round"
        style={{ transition:"stroke-dasharray 0.4s" }}/>
      <text x={size/2} y={size/2+5}
        textAnchor="middle" fontSize={13} fontWeight={600}
        fill={color}
        style={{ transform:`rotate(90deg) translate(0px,-${size}px)` }}>
        {Math.round(val*100)}%
      </text>
    </svg>
  );
}

// ── Tile ─────────────────────────────────────────────────
function Tile({ label, value, unit, color, note }) {
  return (
    <div style={{ background:P.card, border:`1px solid ${P.border}`,
                  borderRadius:10, padding:"12px 14px" }}>
      <div style={{ fontSize:10, color:P.txt3, letterSpacing:1,
                    marginBottom:5 }}>{label.toUpperCase()}</div>
      <div style={{ display:"flex", alignItems:"baseline", gap:4 }}>
        <span style={{ fontSize:24, fontWeight:700,
                       color: color||P.txt1,
                       fontVariantNumeric:"tabular-nums",
                       transition:"color 0.3s" }}>{value}</span>
        {unit && <span style={{ fontSize:12, color:P.txt2 }}>{unit}</span>}
      </div>
      {note && <div style={{ fontSize:10, color:P.txt3,
                             marginTop:3 }}>{note}</div>}
    </div>
  );
}

// ── Calibration banner ────────────────────────────────────
function CalBanner({ active, progress, onStart, onStop }) {
  return (
    <div style={{ background:P.card, border:`1px solid ${P.border}`,
                  borderRadius:12, padding:14, marginBottom:14 }}>
      <div style={{ display:"flex", justifyContent:"space-between",
                    alignItems:"center" }}>
        <div>
          <div style={{ fontSize:13, fontWeight:500, color:P.txt1 }}>
            Environment calibration
          </div>
          <div style={{ fontSize:11, color:P.txt2, marginTop:2 }}>
            Improves depth accuracy — run once per location
          </div>
        </div>
        {!active
          ? <button onClick={onStart} style={{
              background:"#0a2040", border:`1px solid ${P.blue}`,
              color:P.blue, borderRadius:8, padding:"7px 14px",
              fontSize:12, fontWeight:600, cursor:"pointer" }}>
              Start (30s)
            </button>
          : <button onClick={onStop} style={{
              background:"#2a0a0a", border:`1px solid ${P.red}`,
              color:P.red, borderRadius:8, padding:"7px 14px",
              fontSize:12, cursor:"pointer" }}>Cancel</button>
        }
      </div>
      {active && (
        <div style={{ marginTop:10 }}>
          <div style={{ display:"flex", justifyContent:"space-between",
                        fontSize:11, color:P.txt2, marginBottom:5 }}>
            <span>Recording environment baseline...</span>
            <span>{Math.round(progress*100)}%</span>
          </div>
          <div style={{ background:P.border, borderRadius:4, height:5 }}>
            <div style={{ width:`${progress*100}%`, height:"100%",
                          background:P.blue, borderRadius:4,
                          transition:"width 0.5s linear",
                          boxShadow:`0 0 8px ${P.blue}` }}/>
          </div>
          <div style={{ fontSize:10, color:P.txt3, marginTop:5 }}>
            Keep the area clear — no people near the ESP32s
          </div>
        </div>
      )}
    </div>
  );
}

// ── Status bar ────────────────────────────────────────────
function StatusBar({ connected, demo, bufFill, bufMax, mode, port, packets }) {
  const pct   = Math.min((bufFill/bufMax)*100, 100);
  const ready = pct >= 100;
  return (
    <div style={{ display:"flex", alignItems:"center", gap:14,
                  padding:"7px 18px",
                  borderBottom:`1px solid ${P.border}`,
                  fontSize:11, color:P.txt2, flexWrap:"wrap" }}>
      <div style={{ display:"flex", alignItems:"center", gap:6 }}>
        <div style={{ width:7, height:7, borderRadius:"50%",
                      background: connected ? P.green : P.red,
                      boxShadow:`0 0 6px ${connected?P.green:P.red}`,
                      transition:"all 0.3s" }}/>
        <span style={{ color: connected ? P.green : P.red }}>
          {demo ? "DEMO MODE" : connected ? `ESP32 — ${port}` : "DISCONNECTED"}
        </span>
      </div>
      <div style={{ display:"flex", alignItems:"center", gap:8, flex:1,
                    minWidth:160 }}>
        <span style={{ whiteSpace:"nowrap" }}>
          {ready ? "Buffer ready" : `Filling ${Math.round(pct)}%`}
        </span>
        <div style={{ flex:1, height:3, background:P.border,
                      borderRadius:2 }}>
          <div style={{ width:`${pct}%`, height:"100%",
                        background: ready ? P.green : P.blue,
                        borderRadius:2, transition:"width 0.3s" }}/>
        </div>
      </div>
      <span>Pkts: {packets||0}</span>
      <span>AI: {mode||"—"}</span>
    </div>
  );
}

// ── Main app ──────────────────────────────────────────────
export default function App() {
  const [d, setD] = useState({
    presence:false, confidence:0, bpm:0, bpm_smoothed:0,
    people_count:0, noise_class:"scanning",
    anomaly_score:0, anomaly_flag:false,
    priority:"CLEAR", survival_window:"—",
    waveform:[], connected:false, demo_mode:true,
    buffer_fill:0, buffer_max:300, mode:"booting",
    cal_active:false, cal_progress:0,
    rssi:-70, packets:0, port:"—",
    depth:{ depth_m:0, distance_m:0, confidence:0,
            signal_pct:0, rssi_delta:0 },
  });

  const wsRef    = useRef(null);
  const retryRef = useRef(null);

  const connect = useCallback(() => {
    try {
      const ws = new WebSocket(WS);
      wsRef.current = ws;
      ws.onmessage = e => { try { setD(JSON.parse(e.data)); } catch{} };
      ws.onclose   = () => { retryRef.current = setTimeout(connect, 2000); };
      ws.onerror   = () => ws.close();
    } catch { retryRef.current = setTimeout(connect, 2000); }
  }, []);

  useEffect(() => {
    connect();
    return () => { wsRef.current?.close(); clearTimeout(retryRef.current); };
  }, [connect]);

  const startCal = () =>
    fetch(`${API}/calibrate/start`, { method:"POST" });
  const stopCal  = () =>
    fetch(`${API}/calibrate/stop`,  { method:"POST" });

  const ps  = PRI[d.priority] || PRI.CLEAR;
  const dep = d.depth || {};

  return (
    <div style={{ minHeight:"100vh", background:P.bg,
                  color:P.txt1,
                  fontFamily:"system-ui,-apple-system,sans-serif" }}>
      <style>{`*{box-sizing:border-box;margin:0;padding:0}
        @keyframes pulse{0%,100%{opacity:1}50%{opacity:.65}}`}
      </style>

      <StatusBar connected={d.connected} demo={d.demo_mode}
        bufFill={d.buffer_fill} bufMax={d.buffer_max}
        mode={d.mode} port={d.port} packets={d.packets}/>

      <div style={{ maxWidth:700, margin:"0 auto",
                    padding:"18px 16px" }}>

        {/* Header */}
        <div style={{ display:"flex", alignItems:"center",
                      gap:12, marginBottom:18 }}>
          <div style={{ width:44, height:44, borderRadius:10,
                        background: d.presence
                          ? "rgba(0,230,118,0.12)" : P.card,
                        border:`1.5px solid ${d.presence?P.green:P.border}`,
                        display:"flex", alignItems:"center",
                        justifyContent:"center", fontSize:22,
                        transition:"all 0.4s" }}>◎</div>
          <div>
            <div style={{ fontSize:21, fontWeight:700 }}>PulseFind</div>
            <div style={{ fontSize:11, color:P.txt2 }}>
              Through-wall survivor detection · ₹900
            </div>
          </div>
          <div style={{ marginLeft:"auto", textAlign:"right" }}>
            <div style={{ fontSize:32, fontWeight:800, lineHeight:1,
                          color: d.people_count>0 ? P.green : P.txt3,
                          transition:"color 0.4s" }}>
              {d.people_count}
            </div>
            <div style={{ fontSize:10, color:P.txt3 }}>
              SURVIVOR{d.people_count!==1?"S":""}
            </div>
          </div>
        </div>

        {/* Structural alert */}
        {d.anomaly_flag && (
          <div style={{ background:"#2a000022",
                        border:`1.5px solid ${P.red}`,
                        borderRadius:10, padding:"10px 16px",
                        display:"flex", alignItems:"center",
                        gap:10, marginBottom:14,
                        animation:"pulse 1s ease infinite" }}>
            <span style={{ fontSize:20 }}>⚠</span>
            <div>
              <div style={{ color:P.red, fontWeight:600,
                            fontSize:13 }}>STRUCTURAL WARNING</div>
              <div style={{ color:"#ff8a80", fontSize:11,
                            marginTop:2 }}>
                Abnormal vibration — consider evacuating.
                Danger: {Math.round(d.anomaly_score*100)}%
              </div>
            </div>
          </div>
        )}

        {/* ── RUBBLE MAP ─────────────────────────────── */}
        <div style={{ background:P.surf,
                      border:`1px solid ${P.border}`,
                      borderRadius:12, padding:14,
                      marginBottom:14 }}>
          <div style={{ fontSize:11, color:P.txt3, letterSpacing:1,
                        marginBottom:10 }}>
            THROUGH-WALL SURVIVOR LOCATION MAP
          </div>
          <RubbleMap
            depth_m    ={dep.depth_m    || 0}
            distance_m ={dep.distance_m || 0}
            confidence ={dep.confidence || 0}
            signal_pct ={dep.signal_pct || 0}
            presence   ={d.presence}
            priority   ={d.priority}
          />
          <div style={{ display:"flex", gap:16, marginTop:10,
                        fontSize:11, color:P.txt2, flexWrap:"wrap" }}>
            <span>Depth: <strong style={{ color:P.amber }}>
              {dep.depth_m?.toFixed(2)||"—"} m</strong></span>
            <span>Signal delta: <strong style={{ color:P.txt1 }}>
              {dep.rssi_delta?.toFixed(1)||"—"} dB</strong></span>
            <span>Location conf: <strong
              style={{ color: (dep.confidence||0)>0.5
                       ? P.green : P.amber }}>
              {Math.round((dep.confidence||0)*100)}%</strong></span>
            <span style={{ color:P.txt3, fontSize:10,
                           marginLeft:"auto" }}>
              Based on WiFi signal attenuation model
            </span>
          </div>
        </div>

        {/* ── SURVIVOR CARD ──────────────────────────── */}
        {d.presence ? (
          <div style={{ background:P.surf,
                        border:`1.5px solid ${ps.c}44`,
                        borderRadius:12, padding:18,
                        marginBottom:14,
                        boxShadow:`0 0 30px ${ps.c}0a` }}>
            <div style={{ display:"flex",
                          justifyContent:"space-between",
                          alignItems:"flex-start",
                          marginBottom:14 }}>
              <div>
                <div style={{ fontSize:10, color:P.txt3,
                              marginBottom:4 }}>SURVIVOR DETECTED</div>
                <div style={{ fontSize:20, fontWeight:700 }}>
                  {d.people_count} person
                  {d.people_count!==1?"s":""}
                </div>
              </div>
              <div style={{ background:ps.bg,
                            border:`1.5px solid ${ps.c}`,
                            color:ps.c, borderRadius:8,
                            padding:"5px 12px",
                            fontSize:11, fontWeight:700 }}>
                {ps.label}
              </div>
            </div>

            <div style={{ display:"grid",
                          gridTemplateColumns:"1fr 1fr 72px",
                          gap:10, marginBottom:14 }}>
              <Tile label="Breathing"
                value={d.bpm_smoothed>0
                       ? d.bpm_smoothed.toFixed(1) : "—"}
                unit="BPM"
                color={d.bpm_smoothed<8||d.bpm_smoothed>30 ? P.red
                      :d.bpm_smoothed<12||d.bpm_smoothed>25 ? P.amber
                      : P.green}
                note={d.bpm_smoothed<8 ? "critically low"
                     :d.bpm_smoothed>30 ? "rapid/distressed"
                     :"normal range"} />
              <Tile label="Survival window"
                value={d.survival_window}
                color={ps.c}
                note={`Priority: ${ps.label}`}/>
              <div style={{ display:"flex", flexDirection:"column",
                            alignItems:"center",
                            justifyContent:"center" }}>
                <div style={{ fontSize:10, color:P.txt3,
                              marginBottom:5,
                              letterSpacing:1 }}>CONF</div>
                <Ring val={d.confidence} size={64} color={ps.c}/>
              </div>
            </div>

            <div style={{ background:"#020a14", borderRadius:8,
                          padding:"8px 10px",
                          border:`1px solid ${P.border}` }}>
              <div style={{ fontSize:10, color:P.txt3,
                            marginBottom:6,
                            letterSpacing:1 }}>
                LIVE BREATHING WAVEFORM
              </div>
              <Wave data={d.waveform} color={ps.c}/>
            </div>
          </div>
        ) : (
          <div style={{ background:P.surf,
                        border:`1px solid ${P.border}`,
                        borderRadius:12, padding:32,
                        textAlign:"center", marginBottom:14 }}>
            <div style={{ fontSize:28, color:P.txt3,
                          marginBottom:10 }}>◎</div>
            <div style={{ fontSize:14, color:P.txt2 }}>
              Scanning for survivors...
            </div>
            <div style={{ fontSize:11, color:P.txt3, marginTop:6 }}>
              Point both ESP32s at the wall or rubble
            </div>
          </div>
        )}

        {/* ── STATS ROW ──────────────────────────────── */}
        <div style={{ display:"grid",
                      gridTemplateColumns:"repeat(4,1fr)",
                      gap:8, marginBottom:14 }}>
          <Tile label="RSSI"
            value={d.rssi ? `${d.rssi}` : "—"} unit="dB"
            color={d.rssi > -60 ? P.green
                  :d.rssi > -75 ? P.amber : P.red}/>
          <Tile label="Noise"
            value={d.noise_class||"—"} color={P.txt2}/>
          <Tile label="Structure"
            value={d.anomaly_flag ? "WARN" : "OK"}
            color={d.anomaly_flag ? P.red : P.green}/>
          <Tile label="Anomaly"
            value={`${Math.round(d.anomaly_score*100)}%`}
            color={d.anomaly_score>0.6 ? P.red
                  :d.anomaly_score>0.3 ? P.amber : P.green}/>
        </div>

        {/* ── CALIBRATION ────────────────────────────── */}
        <CalBanner active={d.cal_active}
          progress={d.cal_progress}
          onStart={startCal} onStop={stopCal}/>

        {/* Footer */}
        <div style={{ textAlign:"center", fontSize:11,
                      color:P.txt3, paddingTop:4 }}>
          {d.demo_mode
            ? "Demo mode — connect ESP32 and set PULSEFIND_PORT"
            : `Buffer ${d.buffer_fill}/${d.buffer_max} · `
              +`Port ${d.port}`}
        </div>
      </div>
    </div>
  );
}
