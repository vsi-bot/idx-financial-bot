"""Pintu masuk semua bot.

  python main.py collect                 # Bot 1: Inbox + scraper IDX, keluarkan daftar emiten yang berubah
  python main.py process --tickers AADI  # Bot 2 + Bot 3 untuk emiten tertentu
  python main.py run-all                 # semuanya berurutan (untuk uji coba / self-hosted)
  python main.py process --tickers AADI --force --periods 3Q26   # paksa hitung & kirim ulang
"""
import argparse
import json
import logging
import os
import sys


def setup_logging():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
    for noisy in ("googleapiclient", "pdfminer", "pypdf", "matplotlib", "PIL", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def gh_output(name, value):
    path = os.getenv("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def cmd_collect(args):
    from bot1_collector import collector
    from bot3_narrator import narrator
    changed = set(collector.run(scrape_allowed=not args.no_scrape))
    try:                                          # data pasar harian (PBV): sekali per run, sebelum proses paralel
        from core import market
        from core.storage import get_storage
        from core.sysfiles import watchlist
        market.sync(get_storage(), list(watchlist().keys()))
    except Exception as e:
        print("Data pasar dilewati:", e)
    try:                                          # Data Stock Information dari market-data-collector (read-only)
        from core import stockdata
        from core.storage import get_storage
        from core.sysfiles import watchlist
        stockdata.sync(get_storage(), list(watchlist().keys()))
    except Exception as e:
        print("Data Stock Information dilewati:", e)
    try:                                          # masukan Claude Duet -> Pelacak Masalah, lalu perbarui sheet-nya
        from bot3_narrator import duet
        from core import pelacak
        from core.storage import get_storage
        st_ = get_storage()
        duet.process_evaluations(st_)
        pelacak.publish(st_)
    except Exception as e:
        print("Pelacak Masalah dilewati:", e)
    extra = {t.strip().upper() for t in (args.extra or "").split(",") if t.strip()}
    tickers = sorted(changed | extra)
    print("Emiten untuk diproses:", tickers or "(tidak ada)")
    gh_output("tickers", json.dumps(tickers))
    gh_output("outbox", "true" if narrator.pending_count() else "false")
    return tickers


def cmd_process(args, tickers=None):
    """Bot 2 + tahap persiapan Bot 3 (narasi & gambar masuk antrean, belum dikirim)."""
    from core import activity
    from bot2_extractor import extractor
    from bot3_narrator import narrator
    tickers = tickers or [t.strip().upper() for t in (args.tickers or "").split(",") if t.strip()]
    periods = [p.strip().upper() for p in (args.periods or "").split(",") if p.strip()] or None
    failed = []
    for tk in tickers:
        try:
            data = extractor.run(tk, force=args.force)
            if data.get("periods"):
                staged = narrator.stage(tk, data, force_periods=periods if args.force else None)
                logging.info("%s: masuk antrean kirim: %s", tk, staged or "-")
        except Exception as e:
            logging.exception("%s gagal diproses", tk)
            activity.add(f"{tk}: pemrosesan gagal ({type(e).__name__}: {e})", "error")
            failed.append(tk)
    return failed


def cmd_ekstrak(args):
    """Dokumen pendukung: pindahkan dari Inbox lalu ekstrak fakta (satu permintaan Gemini per dokumen)."""
    from core import docs
    from core.storage import get_storage
    from core.sysfiles import watchlist
    st = get_storage()
    if args.paksa:                       # dokumen yang dilewati (mis. annual report lama) diekstrak atas permintaan
        print(f"Dimasukkan lagi ke antrean: {docs.requeue(st, args.paksa.replace(';', ',').split(','))} dokumen")
    docs.route_support(st, watchlist())
    q = docs.extract_pending(st, max_docs=args.max)
    print(f"Antrean ekstraksi: {q.get('pending', 0)} dokumen menunggu; tunggu kuota sampai: {q.get('retry_after') or '-'}")


def cmd_pratinjau(args):
    """Pratinjau rilis tanpa mengirim ke Discord: gambar tabel, narasi, spreadsheet -> folder pratinjau/."""
    from pathlib import Path
    from bot2_extractor import extractor, metrics, release_book
    from bot3_narrator import narrative, table_image
    from bot3_narrator.facts import check
    from core import docs
    from core.periods import Period
    from core.storage import get_storage
    from core.sysfiles import watchlist
    out = Path("pratinjau")
    out.mkdir(exist_ok=True)
    st, wl = get_storage(), watchlist()
    for tk in [t.strip().upper() for t in args.tickers.split(",") if t.strip()]:
        data = extractor.run(tk, force=True)
        keys = sorted(data["periods"])
        pers = [Period.parse_label(p.strip().upper()) for p in args.periods.split(",") if p.strip()] or \
            [Period.parse_key(keys[-1])]
        for P in pers:
            table = metrics.build(data, P)
            data["docs"] = {"facts": docs.load_facts(st, tk, P)}
            title, paras, facts = narrative.build(table, data, None, wl.get(tk))
            bad = check(paras, facts)
            (out / f"{tk}_{P.label}_narasi.md").write_text(
                f"# {title}\n\n" + "\n\n".join(paras) + (f"\n\n<!-- pemeriksa: {bad} -->" if bad else "") + "\n",
                encoding="utf-8")
            table_image.render(table, data.get("name", tk), tk, data["currency"], out / f"{tk}_{P.label}_tabel.png")
            release_book.build(out / f"{tk}_{P.label}_spreadsheet.xlsx", table, data)
            print(f"{tk} {P.label}: pratinjau dibuat; fakta dokumen dipakai: {len(data['docs']['facts'])}; pemeriksa: {bad or 'lolos'}")


def cmd_duet_antrean(args):
    """Lepas emiten yang datanya sudah lengkap ke antrean Claude Duet (paket JSON berisi tabel, tiga laporan,
    data saham, dan fakta hasil ekstrak Gemini yang sudah diverifikasi)."""
    from bot2_extractor import metrics, store
    from bot3_narrator import duet, narrative
    from core import docs, market
    from core.periods import Period
    from core.storage import get_storage
    from core.sysfiles import watchlist
    st = get_storage()
    mc = market.load_cache(st)
    want = [t.strip().upper() for t in (args.tickers or "").split(",") if t.strip()]
    pool = want or sorted(watchlist().keys())
    cap = {}
    for code, days in (mc.get("px") or {}).items():
        if days:
            last = days[max(days)]
            if isinstance(last, (list, tuple)) and len(last) > 1 and last[0] and last[1]:
                cap[code] = last[0] * last[1]
    if not want:                                  # urut kapitalisasi pasar terbesar dulu
        pool.sort(key=lambda t: -cap.get(t, 0))
    rows, chosen = [], []
    latest_all = None
    for tk in pool:
        if len(chosen) >= args.jumlah:
            break
        try:
            data = store.load(tk)
            if not data.get("periods"):
                rows.append((tk, "-", "data laporan belum ada", 0))
                continue
            P = Period.parse_key(sorted(data["periods"])[-1])
            latest_all = latest_all or P
            if not want and P.key < latest_all.key:
                rows.append((tk, P.label, f"laporan terbaru belum {latest_all.label}", 0))
                continue
            table = metrics.build(data, P)
            if table.get("status") not in ("PASS", "WARN"):
                rows.append((tk, P.label, f"validasi tabel {table.get('status')}", 0))
                continue
            facts = docs.load_facts(st, tk, P) or []
            if len(facts) < args.min_fakta:
                rows.append((tk, P.label, f"fakta dokumen pendukung baru {len(facts)} (min. {args.min_fakta})",
                             len(facts)))
                continue
            market.attach(data, mc)
            data["docs"] = {"facts": facts}
            title, paras, _ = narrative.build(table, data)
            duet.queue(st, data, P, table, paras, title)
            chosen.append(tk)
            rows.append((tk, P.label, "DILEPAS ke antrean", len(facts)))
        except Exception as e:
            rows.append((tk, "-", f"gagal: {type(e).__name__}: {str(e)[:120]}", 0))
    print("\n=== Antrean Claude Duet ===")
    for tk, per, why, nf in rows:
        print(f"{tk:6} {per:6} fakta={nf:3}  {why}")
    print(f"\nDilepas: {len(chosen)} emiten -> {', '.join(chosen) or '-'}")
    st.write_json(duet.DIR, "rilis_terakhir.json", {"dilepas": chosen, "rincian": rows})
    return chosen


def cmd_send(args=None):
    """Bot 3 tahap akhir: kirim antrean ke Discord berurutan per emiten."""
    from bot3_narrator import narrator
    n = narrator.send_outbox()
    print(f"Terkirim ke Discord: {n} laporan")


def main():
    setup_logging()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--extra", help="emiten tambahan untuk diproses ulang, pisahkan koma")
    c.add_argument("--no-scrape", action="store_true")
    p = sub.add_parser("process")
    p.add_argument("--tickers", required=True)
    p.add_argument("--force", action="store_true", help="hitung ulang & kirim ulang narasi")
    p.add_argument("--periods", help="dengan --force: periode yang dikirim ulang, mis. 3Q26")
    sub.add_parser("send")
    pv = sub.add_parser("pratinjau", help="buat gambar, narasi & spreadsheet tanpa mengirim (ke folder pratinjau/)")
    pv.add_argument("--tickers", required=True)
    pv.add_argument("--periods", default="")
    dg = sub.add_parser("diagnosa", help="tampilkan struktur file Excel di folder emiten (nama sheet, sel awal)")
    dg.add_argument("--ticker", required=True)
    dg.add_argument("--period", required=True)
    sub.add_parser("perintah", help="perintah slash Discord (/pdf /word /excel) dari env PERINTAH")
    sub.add_parser("daftar-perintah", help="daftarkan perintah slash ke server Discord")
    e = sub.add_parser("ekstrak", help="dokumen pendukung -> fakta terverifikasi (Gemini)")
    e.add_argument("--max", type=int, default=30)
    e.add_argument("--paksa", default="", help="kode emiten (koma): ekstrak juga dokumen yang dilewati")
    da = sub.add_parser("duet-antrean", help="lepas emiten yang datanya lengkap ke antrean Claude Duet")
    da.add_argument("--jumlah", type=int, default=10)
    da.add_argument("--tickers", default="", help="kosong = pilih otomatis (kapitalisasi terbesar yang lengkap)")
    da.add_argument("--min-fakta", dest="min_fakta", type=int, default=5)
    r = sub.add_parser("run-all")
    r.add_argument("--no-scrape", action="store_true")
    r.add_argument("--force", action="store_true")
    r.add_argument("--periods")
    r.add_argument("--extra")
    args = ap.parse_args()
    from core import activity
    failed = []
    try:
        if args.cmd == "collect":
            cmd_collect(args)
        elif args.cmd == "process":
            failed = cmd_process(args)
        elif args.cmd == "send":
            cmd_send(args)
        elif args.cmd == "ekstrak":
            cmd_ekstrak(args)
        elif args.cmd == "pratinjau":
            cmd_pratinjau(args)
        elif args.cmd == "diagnosa":
            from openpyxl import load_workbook
            from bot1_collector.collector import period_path
            from core.periods import Period
            from core.storage import get_storage
            st = get_storage()
            fid = st.folder(period_path(args.ticker.upper(), Period.parse_label(args.period.upper())), create=False)
            for f in st.list(fid):
                print("FILE:", f["name"], f.get("size"))
                if f["name"].lower().endswith(".xlsx"):
                    from pathlib import Path as _P
                    loc = _P("diag.xlsx")
                    st.download(f["id"], loc)
                    wb = load_workbook(loc, read_only=True)
                    for ws in wb.worksheets[:12]:
                        cells = [c for row in ws.iter_rows(min_row=1, max_row=4, max_col=3, values_only=True) for c in row if c]
                        print("  SHEET:", ws.title, "|", str(cells)[:200])
                        if ws.title in ("1000000m", "3311000m", "3210000m"):
                            for i, row in enumerate(ws.iter_rows(min_row=1, max_row=14, max_col=6, values_only=True)):
                                print("    ROW", i + 1, [str(c)[:40] if c is not None else None for c in row])
        elif args.cmd == "duet-antrean":
            cmd_duet_antrean(args)
        elif args.cmd == "perintah":
            from bot3_narrator import commands
            commands.run_from_env()
        elif args.cmd == "daftar-perintah":
            from bot3_narrator import commands
            commands.register()
        else:
            args.tickers = None
            tickers = cmd_collect(args)
            if tickers:
                failed = cmd_process(args, tickers)
            cmd_send(args)
    except Exception as e:
        if any(w in str(e).lower() for w in ("quota", "too many times", "rate limit", "kuota")):
            activity.add(f"Kuota layanan tercapai ({e}); dilanjutkan pada putaran berikutnya.", "warn")
            failed = []
        else:
            raise
    finally:
        activity.flush(args.cmd + (f"_{args.tickers.replace(',', '-')}" if getattr(args, "tickers", None) else ""))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
