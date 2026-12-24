"""Bot sinyal XAUUSD: swing breakout (fractal 3), default M15, SL 20,00 / TP 50,00 poin (200/500 pips).
Mengirim level Buy Stop / Sell Stop ke Telegram. Tidak membuka order otomatis."""
import os, json, requests
from datetime import datetime, timedelta, timezone

SYMBOL = "XAU/USD"
N = 3                                   # fractal: 3 candle kiri & kanan
TF = int(os.getenv("TF_MIN") or "15")     # timeframe dalam menit (5 atau 15)
SL = float(os.getenv("SL_USD") or "20")   # 20,00 poin = 200 pips
TP = float(os.getenv("TP_USD") or "50")   # 50,00 poin = 500 pips
TZ_H = int(os.getenv("TZ_OFFSET") or "8") # 7 = WIB, 8 = WITA, 9 = WIT
STATE_FILE = "state.json"

def fmt(x):
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

def wib(t):
    return (t + timedelta(hours=TZ_H)).strftime("%H:%M")

def last_swings(c):
    """Swing high/low terakhir yang sudah terkonfirmasi (aturan sama dengan backtest)."""
    n, hi, lo = len(c), None, None
    for i in range(N, n - N):
        h, l = c[i][2], c[i][3]
        if h > max(x[2] for x in c[i-N:i]) and h > max(x[2] for x in c[i+1:i+N+1]):
            hi = h
        if l < min(x[3] for x in c[i-N:i]) and l < min(x[3] for x in c[i+1:i+N+1]):
            lo = l
    return hi, lo

def new_state():
    return dict(log=[], recap_month=None, mode="idle", since=None, sent_hi=None, sent_lo=None,
                used_hi=None, used_lo=None, side=None, entry=None, sl=None, tp=None)


def month_of(iso):
    return (datetime.fromisoformat(iso) + timedelta(hours=TZ_H)).strftime("%Y-%m")

def ribu(n):
    return f"{n:+,}".replace(",", ".")

def recap_text(log, month, title):
    rows = [x for x in log if month is None or month_of(x["t"]) == month]
    n = len(rows)
    if n == 0:
        return f"📈 REKAP {title}: belum ada trade."
    tp = sum(1 for x in rows if x["res"] == "TP"); sl = n - tp
    pips = sum(x["pips"] for x in rows)
    gw = sum(x["pips"] for x in rows if x["pips"] > 0)
    gl = -sum(x["pips"] for x in rows if x["pips"] < 0)
    pf = f"{gw/gl:.2f}".replace(".", ",") if gl else "-"
    cur = worst = 0
    for x in rows:
        cur = cur + 1 if x["res"] == "SL" else 0
        worst = max(worst, cur)
    be = 100 * SL / (SL + TP)
    return (f"📈 REKAP {title} (XAUUSD M{TF})\n"
            f"Trade: {n} | TP: {tp} | SL: {sl}\n"
            f"Win rate: {100*tp/n:.1f}% (titik impas {be:.1f}%)\n".replace(".", ",") +
            f"Pips: {ribu(pips)} | Profit factor: {pf}\n"
            f"Rugi beruntun terpanjang: {worst}")

def signal_text(bh, bl, update):
    head = "🔄 GESER ORDER" if update else "📊 ORDER BARU"
    s = [f"{head} — XAUUSD M{TF}"]
    if bh is not None:
        s.append(f"BUY STOP  : {fmt(bh)}\n   SL {fmt(bh-SL)} | TP {fmt(bh+TP)}")
    else:
        s.append("BUY STOP dilewati (harga sudah di atas swing high atau level baru dipakai).")
    if bl is not None:
        s.append(f"SELL STOP : {fmt(bl)}\n   SL {fmt(bl+SL)} | TP {fmt(bl-TP)}")
    else:
        s.append("SELL STOP dilewati (harga sudah di bawah swing low atau level baru dipakai).")
    s.append("Pasang yang tertera. Kalau salah satu kena, hapus yang lain. SL/TP jangan diubah.")
    return "\n".join(s)

def step(c, st):
    """c: candle yang sudah selesai [(waktu_utc, o, h, l, c)], urut naik. Return daftar (jenis, teks)."""
    st.setdefault("log", []); st.setdefault("recap_month", None)
    msgs, before = [], json.dumps(st, sort_keys=True)
    if st["since"] is None:
        new = []
    else:
        since = datetime.fromisoformat(st["since"])
        new = [x for x in c if x[0] > since]
    for t, o, h, l, cl in new:
        if st["mode"] == "pending":
            hi, lo = st["sent_hi"], st["sent_lo"]
            tB = hi is not None and h >= hi
            tS = lo is not None and l <= lo
            if tB and tS:
                side = "BUY" if abs(hi - o) <= abs(o - lo) else "SELL"
            else:
                side = "BUY" if tB else ("SELL" if tS else None)
            if side:
                lvl = hi if side == "BUY" else lo
                sl = lvl - SL if side == "BUY" else lvl + SL
                tp = lvl + TP if side == "BUY" else lvl - TP
                st.update(mode="long" if side == "BUY" else "short", side=side, entry=lvl, sl=sl, tp=tp,
                          sent_hi=None, sent_lo=None)
                if side == "BUY": st["used_hi"] = lvl
                else: st["used_lo"] = lvl
                other = "SELL" if side == "BUY" else "BUY"
                msgs.append(("TRIGGER", f"✅ {side} STOP kena di ±{fmt(lvl)} ({wib(t)} WIB)\n"
                             f"HAPUS {other} STOP kalau masih ada.\nSL {fmt(sl)} | TP {fmt(tp)} — jangan diubah."))
        if st["mode"] in ("long", "short"):      # cek SL/TP (SL dihitung dulu bila sama candle)
            if st["mode"] == "long": hitsl, hittp = l <= st["sl"], h >= st["tp"]
            else: hitsl, hittp = h >= st["sl"], l <= st["tp"]
            if hitsl or hittp:
                st["log"].append(dict(t=t.isoformat(), side=st["side"], res="SL" if hitsl else "TP",
                                      pips=-int(SL*10) if hitsl else int(TP*10)))
                if hitsl:
                    msgs.append(("SL", f"❌ SL kena ({st['side']}) ±{fmt(st['sl'])}, rugi ±{int(SL*10)} pips. "
                                 "Tunggu sinyal berikutnya." + (" (SL & TP di candle sama, cek riwayat broker)" if hittp else "")))
                else:
                    msgs.append(("TP", f"🎯 TP kena ({st['side']}) ±{fmt(st['tp'])}, profit ±{int(TP*10)} pips. "
                                 "Tunggu sinyal berikutnya."))
                st.update(mode="idle", side=None, entry=None, sl=None, tp=None)
    if st["mode"] in ("idle", "pending"):
        hi, lo = last_swings(c)
        price = c[-1][4]
        bh = hi if (hi is not None and hi != st["used_hi"] and price < hi) else None
        bl = lo if (lo is not None and lo != st["used_lo"] and price > lo) else None
        if (bh, bl) != (st["sent_hi"], st["sent_lo"]):
            if bh is None and bl is None:
                if st["mode"] == "pending":
                    msgs.append(("CANCEL", "⚠️ Hapus semua pending order XAUUSD. Tunggu swing baru."))
                st.update(mode="idle", sent_hi=None, sent_lo=None)
            else:
                msgs.append(("SIGNAL", signal_text(bh, bl, st["mode"] == "pending") + f"\nHarga: {fmt(price)} ({wib(c[-1][0])} WIB)"))
                st.update(mode="pending", sent_hi=bh, sent_lo=bl)
    cur_m = (c[-1][0] + timedelta(hours=TZ_H)).strftime("%Y-%m")
    if st["recap_month"] is None:
        st["recap_month"] = cur_m
    elif st["recap_month"] != cur_m:
        msgs.append(("RECAP", recap_text(st["log"], st["recap_month"], st["recap_month"]) + "\n\n" +
                     recap_text(st["log"], None, "total sejak bot jalan") +
                     "\n(Estimasi bot dari candle, bukan akun broker. Catatan demo-mu yang jadi patokan.)"))
        st["recap_month"] = cur_m
    if json.dumps(st, sort_keys=True) != before or st["since"] is None:
        st["since"] = c[-1][0].isoformat()
    return msgs

# ---------- I/O ----------
def fetch_candles():
    r = requests.get("https://api.twelvedata.com/time_series", timeout=30, params=dict(
        symbol=SYMBOL, interval=f"{TF}min", outputsize=300, timezone="UTC", order="ASC",
        apikey=os.environ["TD_API_KEY"]))
    d = r.json()
    if "values" not in d:
        raise RuntimeError(d.get("message", str(d)))
    out = []
    for v in d["values"]:
        t = datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        out.append((t, float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"])))
    return sorted(out, key=lambda x: x[0])

def send(text):
    r = requests.post(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", timeout=30,
                      data=dict(chat_id=os.environ["TG_CHAT_ID"], text=text))
    r.raise_for_status()

def main():
    if os.getenv("TEST_MODE") == "1":
        send("✅ Bot XAUUSD tersambung ke Telegram.")
        return
    now = datetime.now(timezone.utc)
    c = [x for x in fetch_candles() if x[0] + timedelta(minutes=TF) <= now]
    if not c or now - (c[-1][0] + timedelta(minutes=TF)) > timedelta(minutes=30):
        print("Pasar tutup / data lama, lewati.")
        return
    st = json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else new_state()
    for kind, text in step(c, st):
        send(text)
    json.dump(st, open(STATE_FILE, "w"), indent=1)

if __name__ == "__main__":
    main()
    
