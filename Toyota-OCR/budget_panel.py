"""Monitor local. HTML generat doar din valorile numerice ale registrului."""
from html import escape
from budget import Snapshot

def fmt(n):
    return f'{n:,}'.replace(',','.')

def panel(snapshot: Snapshot | None):
    def card(pool):
        used=pool.input_tokens+pool.output_tokens
        booked=used+pool.reserved+pool.other_usage
        cap=pool.local_cap
        percent=min(100,100*booked/cap) if cap else 0
        model='GPT-5.4 mini' if pool.group=='standard' else 'GPT-5.4'
        cases='Note simple și liste clare' if pool.group=='standard' else 'Câmpuri ambigue și ordere pe aceeași pagină'
        state={'ok':'În limite','warning':'Buget redus','blocked':'Oprit'}[pool.state]
        rows=[('Intrare / ieșire',fmt(pool.input_tokens)+' / '+fmt(pool.output_tokens)),
              ('Consum Toyota',fmt(used)),('Rezervări în curs sau neconfirmate',fmt(pool.reserved)),
              ('Alte proiecte · declarat manual',fmt(pool.other_usage)),
              ('Cotă zilnică a grupei',fmt(pool.daily_quota)),
              ('Rezervă de siguranță',fmt(pool.daily_quota-cap))]
        details=''.join(f'<div><dt>{k}</dt><dd>{v}</dd></div>' for k,v in rows)
        return f"""<article class="{pool.group}">
        <div class="top"><h2>{model}</h2><span class="pill {pool.state}">{state}</span></div>
        <p>{cases}</p><div class="balance">{fmt(pool.available)}</div>
        <div class="label">tokeni disponibili din {fmt(cap)} alocați</div>
        <div class="bar" role="meter" aria-label="Procent utilizat din buget" aria-valuenow="{percent:.1f}"
             aria-valuemin="0" aria-valuemax="100"><div style="width:{percent:.2f}%"></div></div>
        <small>{percent:.1f}% din plafon folosit sau rezervat</small><dl>{details}</dl>
        </article>"""
    if snapshot is None:
        content='<article><h2>Buget indisponibil</h2><p>Verifică registrul local și configurarea. Apelurile AI sunt blocate până la verificare.</p></article>'
    else:
        content=f"""<div class="grid">{''.join(card(p) for p in snapshot.pools)}</div>
        <footer><b>Limita unei cereri este de {fmt(snapshot.max_request_tokens)} de tokeni.</b>
        La depășirea bugetului, orderul rămâne pentru verificare manuală.
        <p>Ziua {escape(snapshot.day_utc)} UTC · Resetare la 00:00 UTC · Actualizare la 30 de secunde</p>
        </footer>"""
    return ("""<!doctype html><html lang="ro"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="30">
    <title>Toyota · Buget tokeni</title><style>
    *{box-sizing:border-box}body{margin:0;background:#0b1521;color:#f1f5fc;font:16px/1.5 'Segoe UI',sans-serif}
    main{max-width:1060px;margin:0 auto;padding:clamp(20px,4vw,48px)}
    header,.top,dl div{display:flex;align-items:center;justify-content:space-between;gap:14px}
    header{border-bottom:1px solid #30445a;padding-bottom:18px;flex-wrap:wrap}
    header b{font-size:13px;color:#75dfcf;letter-spacing:1.6px}
    a{color:#d5e5f6;text-decoration:none;border:1px solid #3c526a;padding:6px 15px;border-radius:8px;font-size:14px}
    h1{font-size:clamp(29px,4.2vw,40px);margin:26px 0 6px;letter-spacing:-.7px}h2{font-size:23px;margin:0}
    p,small,dt,footer,.label{color:#b4c6dc}p{margin:4px 0 12px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin:24px 0}
    article{border:1px solid #314258;border-radius:16px;padding:clamp(18px,2.4vw,28px);background:#142335;--accent:#65dac4}
    .advanced{--accent:#95b9ff}.pill{padding:4px 10px;border-radius:20px;font-size:13px;font-weight:600;white-space:nowrap}
    .ok{color:#88f5cb;background:#153e37}.blocked{color:#ffb5b5;background:#562b39}.warning{color:#ffdf89;background:#574022}
    .balance,dd{font-variant-numeric:tabular-nums}.balance{font-size:clamp(36px,4.5vw,50px);font-weight:650;letter-spacing:-1px;line-height:1.13;color:var(--accent);margin-top:24px}
    .bar{margin:18px 0 4px;background:#36475b;border-radius:8px;height:9px;overflow:hidden}.bar div{background:var(--accent);height:100%}
    dl{font-size:14px;margin:20px 0 0}dl div{padding:9px 0;border-top:1px solid #2b3c50}dd{font-weight:600;margin:0;text-align:right}
    footer{font-size:14px}footer b{color:#edf4ff}footer p{margin-top:12px}
    @media(max-width:780px){.grid{grid-template-columns:1fr}.top{flex-wrap:wrap}header b{font-size:12px}}
    </style></head><body><main>
    <header><b>TOYOTA &nbsp; / &nbsp; TURA DE NOAPTE</b><a href="/">Reîncarcă</a></header>
    <h1>Buget zilnic de tokeni</h1>
    <p>Estimare locală. Consumul altor aplicații intră în calcul doar dacă îl înregistrezi manual.
    Soldul din OpenAI nu este sincronizat.</p>"""+content+"</main></body></html>").encode('utf-8')
