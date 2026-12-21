from pathlib import Path
import csv, sys, time

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
OUT = ROOT / 'outputs'
CAND = DATA / 'universe_candidates.csv'
TARGET = 100
MIN_ROWS = 1500

# Liquid large-cap research seeds. Existing symbols are retained; duplicates are removed.
INDIA = '''AARTIIND ABB ABBOTINDIA ACC ADANIENT ADANIPORTS ABCAPITAL ALKEM AMBUJACEM APOLLOHOSP APOLLOTYRE ASHOKLEY ASTRAL ATUL AUBANK AXISBANK BAJAJ-AUTO BAJFINANCE BAJAJFINSV BALKRISIND BHARTIARTL BPCL BRITANNIA CANBK CHOLAFIN CIPLA COALINDIA COFORGE COLPAL CONCOR COROMANDEL CROMPTON CUMMINSIND DABUR DALBHARAT DEEPAKNTR DIVISLAB DLF DRREDDY EICHERMOT ESCORTS EXIDEIND FEDERALBNK GAIL GLENMARK GODREJCP GODREJPROP GRASIM HAVELLS HCLTECH HDFCAMC HDFCBANK HDFCLIFE HEROMOTOCO HINDALCO HINDCOPPER HINDPETRO HINDUNILVR ICICIBANK ICICIGI ICICIPRULI IDEA IDFCFIRSTB IGL INDHOTEL INDIAMART INDIANB INDRAMEDCO INDUSINDBANK INFY IOC IRCTC ITC JINDALSTEL JIOFIN JSWENERGY JSWSTEEL JUBLFOOD KALYANKJIL KOTAKBANK LALPATHLAB LAURUSLABS LICI LODHA LT LTIM LUPIN M&M M&MFIN MANAPPURAM MARUTI MAXHEALTH MCX MOTHERSON MPHASIS MRF MUTHOOTFIN NATIONALUM NAUKRI NBCC NESTLEIND NHPC NMDC NTPC OBEROIRLT OFSS ONGC PAGEIND PEL PERSISTENT PETRONET PFC PIDILITIND PIIND PNB POWERGRID PPLPHARMA PRESTIGE RECLTD RELIANCE SBICARD SBILIFE SBIN SHREECEM SHRIRAMFIN SIEMENS SJVN SOLARINDS SRF SUNPHARMA SUPREMEIND SUZLON TATACHEM TATACONSUM TATAMOTORS TATAPOWER TATASTEEL TCS TECHM TIINDIA TITAN TORNTPHARM TRENT TVSMOTOR UBL ULTRACEMCO UNIONBANK UPL VBL VEDL VOLTAS WIPRO YESBANK ZOMATO'''.split()
US = '''AAPL ABBV ABT ACGL ACN ADBE ADI ADM ADP ADSK AEP AES AFL AIG AJG AMAT AMGN AMT AMZN ANET ANSS APD APO APP ASML AVGO AXON AZO BA BAC BABA BK BKNG BKR BLK BMY BSX BX C CAT CB CCI CDNS CEG CHTR CI CINF CL CLF CME CMCSA CMI COF COP COST CPRT CRM CRWD CSCO CSGP CSX CTAS CTSH CVNA CVX D DHI DHR DIS DLR DLTR DOCU DOW DPZ DRI DUK DVN DXCM EA EBAY EL ELV EMR ENPH EOG EPAM EQIX EQR ETN ETR EVRG EW EXC FANG FAST FCX FDX FIS FITB FISV FSLR FTNT GD GDDY GE GEV GILD GIS GLW GM GME GOOG GOOGL GS HAL HAS HD HCA HD HYMTF HLT HON HOOD HPQ HRL HSBC HSY HUBS HUM IBM ICE IDXX ILMN INTC INTU ISRG IT JCI JNJ JPM KDP KEY KEYS KHC KKR KLAC KMB KMI KO KR LHX LIN LLY LMT LOW LRCX LVS LYV MA MAR MAS MCD MCHP MCK MCO MDLZ MDT MET META MGM MHK MKC MKL MMM MNST MO MOH MOS MPC MPWR MRK MRNA MRVL MS MSFT MSI MU NDAQ NEE NEM NFLX NIKE NKE NOC NOW NRG NSC NTAP NTRS NVDA NVR NVS NXPI O OKE OMC ON ONON ORCL ORLY OXY PANW PAYC PAYPAL PEP PFE PG PGR PH PLD PLTR PM PNC PPG PPL PRU PSA PSX PTC PWR PYPL QCOM QQQ RCL REGN ROK ROP ROST RTX RSG SBUX SCHW SHEL SHOP SHW SIRI SLB SMCI SNA SNPS SO SPG SPGI SPLK SRE STT STX STLD STT SU SUI SYF SYK T TCOM TDG TDY TEAM TGT TJX TMO TMUS TROW TSLA TSM TT TTWO TXN TXT TYL UBER UDR UHS ULTA UNH UNP UPS URI USB V VEEV VICI VLO VMC VRSK VRSN VRTX VST VTR VTRS WAB WAT WBA WBD WDAY WDC WEC WELL WFC WM WMB WMT WRB WST WYNN XEL XOM XYL YUM ZBH ZBRA ZS'''.split()


def write_candidates():
    DATA.mkdir(parents=True, exist_ok=True)
    existing = {}
    if CAND.exists():
        with CAND.open(encoding='utf-8-sig', newline='') as f:
            for r in csv.DictReader(f):
                if r.get('ticker'): existing[(r.get('market','').upper(), r['ticker'].upper())] = r
    for market, tickers in [('India', INDIA), ('US', US)]:
        for t in tickers:
            existing.setdefault((market,t), {'market':market,'ticker':t,'source':'seed_liquid_large_cap','status':'candidate'})
    with CAND.open('w', encoding='utf-8', newline='') as f:
        w=csv.DictWriter(f, fieldnames=['market','ticker','source','status']); w.writeheader(); w.writerows(existing.values())


def fetch():
    try:
        import yfinance as yf
    except ImportError:
        print('yfinance is not installed. Run: python -m pip install yfinance')
        return 2
    write_candidates()
    OUT.mkdir(exist_ok=True)
    rows=[]
    with CAND.open(encoding='utf-8-sig', newline='') as f:
        candidates=list(csv.DictReader(f))
    for i,r in enumerate(candidates,1):
        market,ticker=r['market'],r['ticker']
        yf_ticker = ticker if market=='US' else ticker + '.NS'
        dest=DATA / f'{ticker}.csv'
        print(f'[{i}/{len(candidates)}] {market} {ticker} -> {yf_ticker}')
        try:
            if dest.exists() and dest.stat().st_size > 5000:
                status='existing'
                import pandas as pd
                df=pd.read_csv(dest)
            else:
                df=yf.download(yf_ticker, start='2016-01-01', auto_adjust=False, progress=False, threads=False)
                if df is None or len(df)==0:
                    rows.append({'market':market,'ticker':ticker,'status':'no_data','rows':0,'start':'','end':''}); continue
                if hasattr(df.columns,'nlevels') and df.columns.nlevels>1:
                    df.columns=[c[0] for c in df.columns]
                df.reset_index(inplace=True)
                df.to_csv(dest,index=False)
                status='downloaded'
            cols={str(c).lower().strip():c for c in df.columns}
            needed=['date','open','high','low','close','volume']
            ok=all(x in cols for x in needed)
            rows.append({'market':market,'ticker':ticker,'status':status if ok else 'invalid_schema','rows':len(df), 'start':str(df[cols['date']].iloc[0])[:10] if ok and len(df) else '', 'end':str(df[cols['date']].iloc[-1])[:10] if ok and len(df) else ''})
        except Exception as e:
            rows.append({'market':market,'ticker':ticker,'status':'error:'+str(e)[:120],'rows':0,'start':'','end':''})
    mf=OUT/'v10_universe_manifest.csv'
    with mf.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['market','ticker','status','rows','start','end']);w.writeheader();w.writerows(rows)
    for market in ['India','US']:
        good=[x for x in rows if x['market']==market and x['status'] in ('downloaded','existing') and int(x['rows'])>=MIN_ROWS]
        print(f'{market}: {len(good)} validated securities (target {TARGET})')
    print('Expansion complete. Review outputs\\v10_universe_manifest.csv before running the robustness matrix.')
    return 0

def run(): sys.exit(fetch())
