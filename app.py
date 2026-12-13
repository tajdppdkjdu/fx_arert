import streamlit as st
import requests
import os
import json
import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta

GIST_ID = os.environ.get("GIST_ID")
GIST_TOKEN = os.environ.get("GIST_TOKEN")
LINE_TOKEN = os.environ.get("LINE_TOKEN")
LINE_USER_ID = os.environ.get("LINE_USER_ID")
MAX_ALERTS_LIMIT = 15

pairs = {
    "USDJPY": "USDJPY=X", "EURJPY": "EURJPY=X", "GBPJPY": "GBPJPY=X",
    "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "EURGBP": "EURGBP=X",
    "AUDJPY": "AUDJPY=X", "CADJPY": "CADJPY=X", "CHFJPY": "CHFJPY=X",
    "GBPAUD": "GBPAUD=X", "AUDUSD": "AUDUSD=X", "USDCAD": "USDCAD=X",
    "USDCHF": "USDCHF=X", 
    "EURAUD": "EURAUD=X",
    "GOLD": "GC=F", "SILVER": "SI=F"
}

@st.cache_data(ttl=300)
def load_data():
    url = f"https://api.github.com/gists/{GIST_ID}"
    headers = {
        "Authorization": f"token {GIST_TOKEN}",
        "Accept": "application/vnd.github.v3+json",
    }
    try:
        res = requests.get(url, headers=headers)
        if res.status_code == 200:
            data = res.json()
            content = data["files"]["alerts.json"]["content"]
            return json.loads(content)
    except Exception as e:
        pass
    # エラー時や初回は空のデータを返す
    return {"alerts": [], "execution_logs": [], "radar": {}}

def save_data(data):
    url = f"https://api.github.com/gists/{GIST_ID}"
    headers = {
        "Authorization": f"token {GIST_TOKEN}",
        "Accept": "application/vnd.github.v3+json",
    }
    payload = {
        "files": {
            "alerts.json": {
                "content": json.dumps(data, ensure_ascii=False, indent=2)
            }
        }
    }
    try:
        requests.patch(url, headers=headers, json=payload)
        st.cache_data.clear()
    except Exception as e:
        pass


def send_line(msg):
    url = "https://api.line.me/v2/bot/message/push"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {LINE_TOKEN}"}
    requests.post(url, headers=headers, json={"to": LINE_USER_ID, "messages": [{"type": "text", "text": msg}]})

def get_current_rate(ticker):
    # 週末など直近1日に足が無い場合（金・銀先物の休場など）は
    # 期間を広げて直近の終値を返すフォールバック付き
    for period, interval in [("1d", "1m"), ("5d", "15m")]:
        df = yf.download(ticker, period=period, interval=interval, progress=False)
        if not df.empty:
            if isinstance(df.columns, pd.MultiIndex): df.columns = df.columns.get_level_values(0)
            val = df['Close'].dropna().iloc[-1]
            return float(val.iloc[0] if isinstance(val, pd.Series) else val)
    return None

def analyze_dow_trend(df):
    highs, lows, closes = df['High'].squeeze(), df['Low'].squeeze(), df['Close'].squeeze()
    times = df.index
    alt_ext = []
    for i in range(6, len(df)):
        fut = min(6, len(df) - 1 - i)
        w_high, w_low = highs.iloc[i-6 : i+fut+1], lows.iloc[i-6 : i+fut+1]
        if highs.iloc[i] == w_high.max(): alt_ext.append({'idx': i, 'val': float(highs.iloc[i]), 'type': 'peak', 'conf': fut==6, 'time': times[i]})
        if lows.iloc[i] == w_low.min(): alt_ext.append({'idx': i, 'val': float(lows.iloc[i]), 'type': 'trough', 'conf': fut==6, 'time': times[i]})
    filtered = []
    for e in alt_ext:
        if not filtered: filtered.append(e)
        else:
            last_e = filtered[-1]
            if last_e['type'] == e['type']:
                if (e['type'] == 'peak' and e['val'] > last_e['val']) or (e['type'] == 'trough' and e['val'] < last_e['val']):
                    filtered[-1] = e
            else: filtered.append(e)
    state, last_trend, baseline = "レンジ", "なし", None
    h_hist, l_hist = [], []
    r_h1 = r_h2 = r_l1 = r_l2 = 0.0
    t_h1 = t_h2 = t_l1 = t_l2 = None
    for i in range(len(df)):
        e = next((x for x in filtered if x['idx'] == i), None)
        if e:
            if e['type'] == 'peak':
                h_hist.append(e)
                if state in ["下降トレンド", "仮下降トレンド"]: baseline = e['val']
            else:
                l_hist.append(e)
                if state in ["上昇トレンド", "仮上昇トレンド"]: baseline = e['val']
            if len(h_hist) >= 2 and len(l_hist) >= 2:
                H1, H2, L1, L2 = h_hist[-2], h_hist[-1], l_hist[-2], l_hist[-1]
                if L1['idx'] < H1['idx'] < L2['idx'] < H2['idx'] and e['idx'] == H2['idx']:
                    if L1['val'] < L2['val'] and H1['val'] < H2['val']:
                        state = "上昇トレンド" if H2['conf'] else "仮上昇トレンド"
                        baseline, last_trend = L2['val'], state
                        r_h1, r_h2, r_l1, r_l2 = H1['val'], H2['val'], L1['val'], L2['val']
                        t_h1, t_h2, t_l1, t_l2 = H1['time'], H2['time'], L1['time'], L2['time']
                elif H1['idx'] < L1['idx'] < H2['idx'] < L2['idx'] and e['idx'] == L2['idx']:
                    if H1['val'] > H2['val'] and L1['val'] > L2['val']:
                        state = "下降トレンド" if L2['conf'] else "仮下降トレンド"
                        baseline, last_trend = H2['val'], state
                        r_h1, r_h2, r_l1, r_l2 = H1['val'], H2['val'], L1['val'], L2['val']
                        t_h1, t_h2, t_l1, t_l2 = H1['time'], H2['time'], L1['time'], L2['time']
        cp = float(closes.iloc[i])
        if state in ["上昇トレンド", "仮上昇トレンド"] and baseline and cp < baseline: state, baseline = "レンジ", None
        elif state in ["下降トレンド", "仮下降トレンド"] and baseline and cp > baseline: state, baseline = "レンジ", None
    state_map = {"上昇トレンド": 1, "仮上昇トレンド": 2, "下降トレンド": 3, "仮下降トレンド": 4, "レンジ": 5}
    return {"code": state_map[state], "name": state, "last": last_trend, "h1": r_h1, "h2": r_h2, "l1": r_l1, "l2": r_l2, "t_h1": t_h1, "t_h2": t_h2, "t_l1": t_l1, "t_l2": t_l2}

def calc_radar_indicators(df):
    df['SMA100'] = df['Close'].rolling(window=100).mean()
    high26 = df['High'].rolling(window=26).max()
    low26 = df['Low'].rolling(window=26).min()
    df['Kijun'] = (high26 + low26) / 2
    return df

def fmt_dt_str(t):
    if not t: return None
    return t.isoformat() if hasattr(t, 'isoformat') else str(t)

def fmt_t(t_str):
    if not t_str: return ""
    try:
        dt = pd.to_datetime(t_str)
        if dt.tzinfo is not None: dt = dt.tz_convert('Asia/Tokyo')
        else: dt = dt.tz_localize('UTC').tz_convert('Asia/Tokyo')
        return dt.strftime('%m/%d %H:%M')
    except: return ""

@st.cache_data(ttl=300, show_spinner=False)
def get_env_status(ticker):
    status = {"dir": "エラー", "dir_1h": "-", "dir_4h": "-", "dir_d": "-", "sim_phase": 1, "sim_cycle": 1, "sim_0_pct": 0, "sim_100_pct": 0, "time_0": None, "time_100": None}
    try:
        df_1h_30d = yf.download(ticker, period="30d", interval="1h", progress=False)
        df_d = yf.download(ticker, period="60d", interval="1d", progress=False)
        if df_1h_30d.empty or df_d.empty: return status
        for df in [df_1h_30d, df_d]:
            if isinstance(df.columns, pd.MultiIndex): df.columns = df.columns.get_level_values(0)
        df_4h = df_1h_30d.resample('4h').agg({'High':'max', 'Low':'min', 'Close':'last'}).dropna()
        df_1h_30d = calc_radar_indicators(df_1h_30d)
        df_4h = calc_radar_indicators(df_4h)
        df_d = calc_radar_indicators(df_d)

        phase, cycle = 1, 1
        pct_0, pct_100, current_lowest = 0.0, 0.0, 0.0
        time_0, time_100, current_lowest_time = None, None, None
        timer, last_mode, cross_time = 0, None, None

        df_sim = df_1h_30d.dropna(subset=['SMA100', 'Kijun']).tail(336)
        for i in range(len(df_sim)):
            c, h, l = float(df_sim['Close'].iloc[i]), float(df_sim['High'].iloc[i]), float(df_sim['Low'].iloc[i])
            k, sma = float(df_sim['Kijun'].iloc[i]), float(df_sim['SMA100'].iloc[i])
            t = df_sim.index[i]
            is_buy_mode = (k > sma)
            if last_mode is not None and is_buy_mode != last_mode:
                cross_time = t
                phase, cycle, pct_0, pct_100, time_0, time_100 = 1, 1, 0.0, 0.0, None, None
            last_mode = is_buy_mode

            if phase == 4:
                if is_buy_mode and c > k: phase, cycle, pct_0, time_0 = 1, 1, h, t
                elif not is_buy_mode and c < k: phase, cycle, pct_0, time_0 = 1, 1, l, t
            elif phase == 1:
                if is_buy_mode:
                    if pct_0 == 0 or h > pct_0: pct_0, time_0 = h, t
                    if c < k:
                        if pct_100 == 0: pct_100, time_100 = sma, t
                        phase, current_lowest, current_lowest_time, timer = 2, l, t, 0
                else:
                    if pct_0 == 0 or l < pct_0: pct_0, time_0 = l, t
                    if c > k:
                        if pct_100 == 0: pct_100, time_100 = sma, t
                        phase, current_lowest, current_lowest_time, timer = 2, h, t, 0
            elif phase in [2, 3]:
                timer += 1
                if (timer >= 72) or (is_buy_mode and c < pct_100) or (not is_buy_mode and c > pct_100):
                    phase = 4
                    continue
                if is_buy_mode:
                    if l < current_lowest: current_lowest, current_lowest_time = l, t
                    if h > pct_0:
                        pct_100, time_100, pct_0, time_0, phase, cycle = current_lowest, current_lowest_time, h, t, 1, cycle + 1
                else:
                    if h > current_lowest: current_lowest, current_lowest_time = h, t
                    if l < pct_0:
                        pct_100, time_100, pct_0, time_0, phase, cycle = current_lowest, current_lowest_time, l, t, 1, cycle + 1

        k1, sma1 = df_1h_30d['Kijun'].iloc[-1], df_1h_30d['SMA100'].iloc[-1]
        c1 = df_1h_30d['Close'].iloc[-1]
        c4, k4 = df_4h['Close'].iloc[-1], df_4h['Kijun'].iloc[-1]
        cd, kd = df_d['Close'].iloc[-1], df_d['Kijun'].iloc[-1]

        main_dir = "買い目線" if k1 > sma1 else "売り目線"
        if phase == 4: main_dir = "方向感無し"
        
        status.update({
            "dir": main_dir,
            "dir_1h": "買" if c1 > k1 else "売", "dir_4h": "買" if c4 > k4 else "売", "dir_d": "買" if cd > kd else "売",
            "sim_phase": phase, "sim_cycle": cycle, "sim_0_pct": pct_0, "sim_100_pct": pct_100,
            "sim_cur_low": current_lowest, "sim_cur_low_t": fmt_dt_str(current_lowest_time),
            "time_0": fmt_dt_str(time_0), "time_100": fmt_dt_str(time_100), "cross_time": fmt_dt_str(cross_time)
        })
    except Exception as e: pass
    return status

st.title("FX 自動アラートシステム")
data = load_data()
alerts = data.get("alerts", [])

if len(alerts) >= MAX_ALERTS_LIMIT:
    st.warning(f"登録上限（{MAX_ALERTS_LIMIT}個）です。")
else:
    with st.expander("🔔 通常アラート（価格・SMA）を設定する"):
        # 🌟 フォームを強制リセットするためのカウンターを用意します
        if 'fk' not in st.session_state:
            st.session_state['fk'] = 0
        fk = st.session_state['fk']
        
        st.write("🔍 **現在のレート確認**")
        c1, c2 = st.columns([3, 1])
        with c1: pair = st.selectbox("通貨ペア", list(pairs.keys()), key=f"na_pair_{fk}")
        with c2: 
            st.write("")
            if st.button("取得", key=f"get_rate_btn_{fk}"):
                rate = get_current_rate(pairs[pair])
                if rate: st.success(f"{pair} : {rate:.5f}")
                else: st.error("取得失敗")
                
        st.write("---")
        tf = st.selectbox("時間足", ["5分足", "15分足", "1時間足", "4時間足"], key=f"na_tf_{fk}")
        
        def cond_ui(label, default_dir_idx=0):
            st.write(f"**{label}**")
            ctype = st.radio("種類", ["① 価格×価格", "② 価格×SMA", "③ SMA×SMA"], horizontal=True, key=f"ctype_{label}_{fk}")
            if ctype == "① 価格×価格":
                price = st.number_input("目標価格", value=0.00000, format="%.5f", key=f"price_{label}_{fk}")
                dir_ = st.radio("条件", ["上回る", "下回る", "交差"], index=default_dir_idx, horizontal=True, key=f"dir_{label}_{fk}")
                return {"type": ctype, "target_price": price, "direction": dir_}
            elif ctype == "② 価格×SMA":
                sma = st.radio("SMA", ["SMA6", "SMA25", "SMA100"], horizontal=True, key=f"sma_{label}_{fk}")
                dir_ = st.radio("条件", ["上回る", "下回る", "交差"], index=default_dir_idx, horizontal=True, key=f"dir2_{label}_{fk}")
                return {"type": ctype, "target_sma": sma, "direction": dir_}
            else:
                s1 = st.radio("SMA(主)", ["SMA6", "SMA25", "SMA100"], horizontal=True, key=f"s1_{label}_{fk}")
                s2 = st.radio("SMA(副)", ["SMA6", "SMA25", "SMA100"], index=1, horizontal=True, key=f"s2_{label}_{fk}")
                dir_ = st.radio("条件", ["上回る", "下回る", "交差"], index=default_dir_idx, horizontal=True, key=f"dir3_{label}_{fk}")
                return {"type": ctype, "sma1": s1, "sma2": s2, "direction": dir_}
                
        cond_a = cond_ui("条件A", default_dir_idx=0)
        logic = st.radio("条件Bの追加", ["条件Aのみ", "AND（条件A かつ 条件B）", "OR（条件A または 条件B）"], index=2, horizontal=True, key=f"na_logic_{fk}")
        cond_b = cond_ui("条件B", default_dir_idx=1) if logic != "条件Aのみ" else None
        
        st.write("---")
        st.write("**⏱️ 制限設定（通常アラート）**")
        col_c, col_t = st.columns(2)
        with col_c: max_count = st.number_input("通知の最大回数 (1〜5回)", min_value=1, max_value=5, value=1, key=f"na_max_count_{fk}")
        with col_t: time_limit_mode = st.selectbox("時間制限", ["なし（1週間で自動無効）", "指定日時まで有効", "指定日時以降に有効"], key=f"na_time_mode_{fk}")
        
        limit_dt = None
        if time_limit_mode != "なし（1週間で自動無効）":
            col_d, col_tm = st.columns(2)
            with col_d: limit_date = st.date_input("日付 (JST)", key=f"na_limit_date_{fk}")
            with col_tm: limit_time = st.time_input("時間 (JST)", value=(datetime.now() + timedelta(hours=1)).time(), key=f"na_limit_time_{fk}")
            limit_dt = datetime.combine(limit_date, limit_time).isoformat()
            
        memo_a = st.text_area("一言メモA（条件A用・空欄可）", placeholder="条件Aを満たした時に上に来るメッセージ", height=80, key=f"na_memo_a_{fk}")
        memo_b = st.text_area("一言メモB（条件B用・空欄可）", placeholder="条件Bを満たした時に上に来るメッセージ", height=80, key=f"na_memo_b_{fk}") if logic != "条件Aのみ" else ""

        if st.button("通常アラートを登録", key=f"submit_btn_{fk}"):
            now_jst = datetime.utcnow() + timedelta(hours=9)
            new_alert = {"type": "normal", "pair": pair, "tf": tf, "logic": logic, "cond_a": cond_a, "cond_b": cond_b, "created_at": now_jst.isoformat(), "max_count": max_count, "current_count": 0, "time_mode": time_limit_mode, "limit_dt": limit_dt, "memo_a": memo_a, "memo_b": memo_b}
            alerts.append(new_alert)
            data["alerts"] = alerts
            save_data(data)
            
            # 🌟 カウンターを+1することで、次の画面では完全に新しい入力フォームが作られます
            st.session_state['fk'] += 1
            st.success("登録しました！")
            st.rerun()

    st.write("---")
    st.write("📈 **トレンドアラートを設定する**")
    t_toggle = st.radio("", ["× (設定しない)", "〇 (設定する)"], horizontal=True, label_visibility="collapsed")
    if t_toggle == "〇 (設定する)":
        alert_t_pair = st.selectbox("通貨ペア (トレンド監視用)", list(pairs.keys()), key="at_pair")
        alert_t_tf = st.selectbox("時間足 (トレンド監視用)", ["5分足", "15分足", "1時間足", "4時間足"], key="at_tf")
        alert_t_curr = st.selectbox("現在のトレンド（手動選択）", ["1. 上昇トレンド", "2. 仮上昇トレンド", "3. 下降トレンド", "4. 仮下降トレンド", "5. レンジ"])
        if alert_t_curr.startswith("1") or alert_t_curr.startswith("2"): sit_opts = ["上昇トレンドが終了したら", "下降トレンドが始まったら"]
        elif alert_t_curr.startswith("3") or alert_t_curr.startswith("4"): sit_opts = ["下降トレンドが終了したら", "上昇トレンドが始まったら"]
        else: sit_opts = ["上昇トレンドが始まったら", "下降トレンドが始まったら", "トレンドが始まったら"]
        alert_sit = st.selectbox("シチュエーション選択", sit_opts)
        base_rate = None
        if "終了したら" in alert_sit:
            st.info("💡 終了判定の基準となるレートを入力してください。")
            base_rate = st.number_input("基準レート", value=0.00000, format="%.5f", key="base_rate")
        st.write("---")
        st.write("**⏱️ 制限設定（トレンドアラート）**")
        t_time_limit_mode = st.selectbox("時間制限", ["なし（1週間で自動無効）", "指定日時まで有効", "指定日時以降に有効"], key="t_time_mode")
        t_limit_dt = None
        if t_time_limit_mode != "なし（1週間で自動無効）":
            t_col_d, t_col_tm = st.columns(2)
            with t_col_d: t_limit_date = st.date_input("日付 (JST)", key="t_date")
            with t_col_tm: t_limit_time = st.time_input("時間 (JST)", value=(datetime.now() + timedelta(hours=1)).time(), key="t_time")
            t_limit_dt = datetime.combine(t_limit_date, t_limit_time).isoformat()
        if st.button("トレンドアラートを登録"):
            now_jst = datetime.utcnow() + timedelta(hours=9)
            new_alert = {"type": "trend", "pair": alert_t_pair, "tf": alert_t_tf, "current_trend": alert_t_curr, "situation": alert_sit, "baseline_rate": base_rate, "created_at": now_jst.isoformat(), "time_mode": t_time_limit_mode, "limit_dt": t_limit_dt}
            alerts.append(new_alert)
            data["alerts"] = alerts
            save_data(data)
            st.success("登録しました！")
            st.rerun()

st.divider()
with st.expander("⚠️ データが壊れて画面が動かない場合の緊急リセット"):
    if st.button("🗑️ アラートデータを全消去する"):
        data["alerts"] = []
        save_data(data)
        st.success("初期化完了！画面をリロードしてください。")
        st.rerun()

st.subheader("📋 登録済みアラート")
if not alerts: st.write("登録されていません。")
def fmt_limit(a):
    tm = a.get('time_mode', 'なし（1週間で自動無効）')
    if tm == 'なし（1週間で自動無効）': return "1週間で無効"
    dt_str = datetime.fromisoformat(a['limit_dt']).strftime('%m/%d %H:%M')
    return f"{dt_str} まで有効" if tm == "指定日時まで有効" else f"{dt_str} 以降有効"

for i, a in enumerate(alerts):
    # 🌟 もしこのアラートが「編集モード」だったら、フォームを表示する
    if st.session_state.get('edit_idx') == i:
        st.markdown(f"**[{i+1}] ✏️ アラートの編集 | {a.get('pair', '不明')}**")
        
        if a.get("type") == "trend":
            st.info("トレンドアラートの編集は現在サポートされていません。一度削除して再登録してください。")
            if st.button("キャンセル", key=f"cancel_t_{i}"):
                st.session_state['edit_idx'] = None
                st.rerun()
        else:
            tf_opts = ["5分足", "15分足", "1時間足", "4時間足"]
            current_tf = a.get('tf', "5分足")
            new_tf = st.selectbox("時間足", tf_opts, index=tf_opts.index(current_tf) if current_tf in tf_opts else 0, key=f"edit_tf_{i}")
            
            def edit_cond_ui(label, default_cond):
                st.write(f"**{label}**")
                ctype_opts = ["① 価格×価格", "② 価格×SMA", "③ SMA×SMA"]
                default_type = default_cond.get('type', "① 価格×価格") if default_cond else "① 価格×価格"
                ctype = st.radio("種類", ctype_opts, index=ctype_opts.index(default_type) if default_type in ctype_opts else 0, horizontal=True, key=f"edit_ctype_{label}_{i}")
                
                dir_opts = ["上回る", "下回る", "交差"]
                default_dir = default_cond.get('direction', "上回る") if default_cond else "上回る"
                dir_idx = dir_opts.index(default_dir) if default_dir in dir_opts else 0

                if ctype == "① 価格×価格":
                    default_price = default_cond.get('target_price', 150.0) if default_cond else 150.0
                    price = st.number_input("目標価格", value=float(default_price), format="%.5f", key=f"edit_price_{label}_{i}")
                    dir_ = st.radio("条件", dir_opts, index=dir_idx, horizontal=True, key=f"edit_dir_{label}_{i}")
                    return {"type": ctype, "target_price": price, "direction": dir_}
                elif ctype == "② 価格×SMA":
                    sma_opts = ["SMA6", "SMA25", "SMA100"]
                    default_sma = default_cond.get('target_sma', "SMA6") if default_cond else "SMA6"
                    sma = st.radio("SMA", sma_opts, index=sma_opts.index(default_sma) if default_sma in sma_opts else 0, horizontal=True, key=f"edit_sma_{label}_{i}")
                    dir_ = st.radio("条件", dir_opts, index=dir_idx, horizontal=True, key=f"edit_dir2_{label}_{i}")
                    return {"type": ctype, "target_sma": sma, "direction": dir_}
                else:
                    sma_opts = ["SMA6", "SMA25", "SMA100"]
                    d_s1 = default_cond.get('sma1', "SMA6") if default_cond else "SMA6"
                    d_s2 = default_cond.get('sma2', "SMA25") if default_cond else "SMA25"
                    s1 = st.radio("SMA(主)", sma_opts, index=sma_opts.index(d_s1) if d_s1 in sma_opts else 0, horizontal=True, key=f"edit_s1_{label}_{i}")
                    s2 = st.radio("SMA(副)", sma_opts, index=sma_opts.index(d_s2) if d_s2 in sma_opts else 1, horizontal=True, key=f"edit_s2_{label}_{i}")
                    dir_ = st.radio("条件", dir_opts, index=dir_idx, horizontal=True, key=f"edit_dir3_{label}_{i}")
                    return {"type": ctype, "sma1": s1, "sma2": s2, "direction": dir_}
            
            new_cond_a = edit_cond_ui("条件A", a.get('cond_a'))
            
            logic_opts = ["条件Aのみ", "AND（条件A かつ 条件B）", "OR（条件A または 条件B）"]
            default_logic = a.get('logic', "条件Aのみ")
            new_logic = st.radio("条件Bの追加", logic_opts, index=logic_opts.index(default_logic) if default_logic in logic_opts else 0, horizontal=True, key=f"edit_logic_{i}")
            
            new_cond_b = edit_cond_ui("条件B", a.get('cond_b')) if new_logic != "条件Aのみ" else None
            
            new_memo_a = st.text_area("一言メモA（条件A用・空欄可）", value=a.get("memo_a", a.get("memo", "")), height=80, key=f"edit_memo_a_{i}")
            new_memo_b = st.text_area("一言メモB（条件B用・空欄可）", value=a.get("memo_b", ""), height=80, key=f"edit_memo_b_{i}") if new_logic != "条件Aのみ" else a.get("memo_b", "")
            
            col_save, col_cancel = st.columns([1, 1])
            with col_save:
                if st.button("💾 保存", key=f"save_{i}"):
                    alerts[i]['tf'] = new_tf
                    alerts[i]['cond_a'] = new_cond_a
                    alerts[i]['logic'] = new_logic
                    alerts[i]['cond_b'] = new_cond_b
                    alerts[i]['memo_a'] = new_memo_a
                    alerts[i]['memo_b'] = new_memo_b
                    alerts[i].pop('memo', None)
                    data["alerts"] = alerts
                    save_data(data)
                    st.session_state['edit_idx'] = None
                    st.success("更新しました！")
                    st.rerun()
            with col_cancel:
                if st.button("❌ キャンセル", key=f"cancel_{i}"):
                    st.session_state['edit_idx'] = None
                    st.rerun()
        st.write("---")
        continue # 編集モードの時は、下の通常の表示を行わない

    # 🌟 通常の表示モード
    try:
        if a.get("type") == "trend":
            st.markdown(f"**[{i+1}] 📈 トレンドアラート | {a.get('pair', '不明')} ({a.get('tf', '不明')})**")
            st.write(f"状況設定: {a.get('situation', '不明')}")
            if a.get('baseline_rate'): st.write(f"基準レート: {a['baseline_rate']:.3f} 割れ")
            st.caption(f"⏱️ 期限: {fmt_limit(a)}")
        else:
            st.markdown(f"**[{i+1}] 🔔 通常アラート | {a.get('pair', '不明')} ({a.get('tf', '不明')})**")
            def fmt_cond(c):
                if not c: return "不明"
                t, d = c.get('type', '不明'), c.get('direction', '不明')
                if t == "① 価格×価格": return f"{t} : {c.get('target_price')} を {d}"
                if t == "② 価格×SMA": return f"{t} : {c.get('target_sma')} を {d}"
                if t == "③ SMA×SMA": return f"{t} : {c.get('sma1')} が {c.get('sma2')} を {d}"
                return f"{t} ({d})"
            st.write(f"A: {fmt_cond(a.get('cond_a'))}")
            logic = a.get('logic', '条件Aのみ')
            cond_b = a.get('cond_b')
            if logic != "条件Aのみ" and cond_b is not None: st.write(f"{logic} \nB: {fmt_cond(cond_b)}")
            
            memo_a_disp = a.get('memo_a', a.get('memo'))
            if memo_a_disp:
                st.write(f"📝 メモA: {memo_a_disp}")
            if a.get('memo_b'):
                st.write(f"📝 メモB: {a.get('memo_b')}")
                
            remain = a.get('max_count', 1) - a.get('current_count', 0)
            st.caption(f"⏱️ 期限: {fmt_limit(a)} ｜ 残り回数: {remain} / {a.get('max_count', 1)} 回")
    except Exception:
        st.warning(f"**[{i+1}] ⚠️ 読み込みエラー**")
        
    # 🌟 ボタンを横並びに配置
    col_btn1, col_btn2, _ = st.columns([1, 1, 3])
    with col_btn1:
        if st.button("削除", key=f"del_{i}"):
            alerts.pop(i)
            data["alerts"] = alerts
            save_data(data)
            st.rerun()
    with col_btn2:
        if st.button("編集", key=f"edit_{i}"):
            st.session_state['edit_idx'] = i
            st.rerun()
    st.write("---")
st.divider()
st.subheader("🌍 環境認識＆手法レーダー (別枠監視)")

radar_data = data.get("radar", {})

with st.expander("レーダーを展開する", expanded=False):
    col_btn1, col_btn2 = st.columns(2)
    with col_btn1:
        if st.button("🔄 全通貨を一括取得する"):
            with st.spinner("全通貨のデータを取得中..."):
                for pair_key, ticker in pairs.items():
                    st.session_state[f"env_cache_{pair_key}"] = get_env_status(ticker)
    with col_btn2:
        if st.button("🛑 全ての監視を一括停止する"):
            for pk in radar_data: radar_data[pk]["active"] = False
            data["radar"] = radar_data
            save_data(data)
            st.success("全て停止しました")
            st.rerun()

    col_h1, col_h2, col_h3, col_h4, col_h5 = st.columns([2, 1.5, 2.5, 3.0, 1.0])
    with col_h1: st.caption("通貨ペア")
    with col_h2: st.caption("個別取得")
    with col_h3: st.caption("目線 (環境認識)")
    with col_h4: st.caption("フェーズ / 基準レート(時間)")
    with col_h5: st.caption("監視")
    st.write("---")

    for pair_key, ticker in pairs.items():
        if pair_key not in radar_data:
            radar_data[pair_key] = {"active": False, "phase": 0, "cycle": 1, "0_pct": 0, "100_pct": 0}
        r_state = radar_data[pair_key]
        col1, col2, col3, col4, col5 = st.columns([2, 1.5, 2.5, 3.0, 1.0])
        with col1: st.write(f"**{pair_key}**")
        with col2:
            if st.button("🔄", key=f"get_{pair_key}"):
                with st.spinner(""): st.session_state[f"env_cache_{pair_key}"] = get_env_status(ticker)
        with col3:
            env_data = st.session_state.get(f"env_cache_{pair_key}")
            if env_data:
                if env_data['dir'] == "エラー": st.write("⚠️ 取得失敗")
                else:
                    mark = "🔴" if env_data['dir'] == "買い目線" else "🔵" if env_data['dir'] == "売り目線" else "⚪️"
                    cross_t = fmt_t(env_data.get('cross_time'))
                    cross_str = f" ({cross_t}〜)" if cross_t else ""
                    st.write(f"{mark} {env_data['dir']}{cross_str}")
                    st.caption(f"1H:{env_data.get('dir_1h')} / 4H:{env_data.get('dir_4h')} / 日:{env_data.get('dir_d')}")
            else: st.write("⚪️ 未取得")
        with col4:
            if r_state["active"]:
                p = r_state.get('phase', 0)
                phase_map = {0: "待機中", 1: "①開始待ち", 2: "②準備待ち", 3: "③ｴﾝﾄﾘｰ待ち", 4: "⚪️方向感無し"}
                st.write(f"**{phase_map.get(p, '待機中')}** (第{r_state.get('cycle', 1)}ｻｲｸﾙ)")
                
                p0, p100, tgt = r_state.get('0_pct', 0), r_state.get('100_pct', 0), r_state.get('target_15m', 0)
                t0, t100, ttgt = r_state.get('time_0'), r_state.get('time_100'), r_state.get('time_tgt')
                cl = r_state.get('current_lowest', 0)
                cl_t = r_state.get('current_lowest_time')
                
                cl_str = f"\n押し/戻り: {cl:.5f} ({fmt_t(cl_t)})" if cl != 0 else ""
                tgt_str = f"\nﾌﾞﾚｲｸ: {tgt:.5f} ({fmt_t(ttgt)})" if tgt else "\nﾌﾞﾚｲｸ: 探索中..."
                
                if p == 1 and p100 != 0: 
                    st.code(f"100%: {p100:.5f} ({fmt_t(t100)})")
                elif p in [2, 3]: 
                    st.code(f"0%: {p0:.5f} ({fmt_t(t0)}){cl_str}\n100%: {p100:.5f} ({fmt_t(t100)}){tgt_str}")
            else:
                if env_data and env_data['dir'] != "エラー":
                    sim_p, sim_c = env_data.get('sim_phase', 1), env_data.get('sim_cycle', 1)
                    sim_0, sim_100 = env_data.get('sim_0_pct', 0), env_data.get('sim_100_pct', 0)
                    t0, t100 = env_data.get('time_0'), env_data.get('time_100')
                    s_cl = env_data.get('sim_cur_low', 0)
                    s_cl_t = env_data.get('sim_cur_low_t')
                    
                    p_str = "①開始待ち" if sim_p == 1 else "②準備/ｴﾝﾄﾘｰ" if sim_p in [2,3] else "⚪️方向感無し"
                    st.write(f"_{p_str}_ (第{sim_c}ｻｲｸﾙ)")
                    
                    s_cl_str = f"\n押し/戻り: {s_cl:.5f} ({fmt_t(s_cl_t)})" if s_cl != 0 else ""
                    
                    if sim_p == 1 and sim_100 != 0: 
                        st.code(f"100%: {sim_100:.5f} ({fmt_t(t100)})")
                    elif sim_p in [2,3] and sim_0 != 0: 
                        st.code(f"0%: {sim_0:.5f} ({fmt_t(t0)}){s_cl_str}\n100%: {sim_100:.5f} ({fmt_t(t100)})")
                else: st.write("待機(停止中)")
        with col5:
            btn_label = "🛑" if r_state["active"] else "👀"
            if st.button(btn_label, key=f"btn_r_{pair_key}"):
                r_state["active"] = not r_state["active"]
                if r_state["active"]:
                    env_data = st.session_state.get(f"env_cache_{pair_key}")
                    if env_data and env_data['dir'] != "エラー":
                        r_state["phase"], r_state["cycle"] = env_data.get("sim_phase", 1), env_data.get("sim_cycle", 1)
                        r_state["0_pct"], r_state["100_pct"] = env_data.get("sim_0_pct", 0), env_data.get("sim_100_pct", 0)
                        r_state["time_0"], r_state["time_100"] = env_data.get("time_0"), env_data.get("time_100")
                        # 🌟 ここが抜けていました！押し安値の引き継ぎを追加！
                        r_state["current_lowest"] = env_data.get("sim_cur_low", 0)
                        r_state["current_lowest_time"] = env_data.get("sim_cur_low_t", "")
                    else:
                        r_state["phase"], r_state["cycle"], r_state["0_pct"], r_state["100_pct"] = 1, 1, 0, 0
                        r_state["current_lowest"], r_state["current_lowest_time"] = 0, ""
                else: r_state["phase"] = 0
                data["radar"] = radar_data
                save_data(data)
                st.rerun()
        st.write("---")
