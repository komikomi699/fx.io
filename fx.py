import streamlit as st
import yfinance as yf
import pandas as pd
import time
import altair as alt
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET

# ---------------------------------------------------------
# 1. ページ基本設定（横ライン強調・サイバー風UI）
# ---------------------------------------------------------
st.set_page_config(
    page_title="USD/JPY 隊長式FX",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# スタイリッシュ＆横長ライン強調 カスタムCSS
st.markdown("""
    <style>
    /* 全体背景と余白切り詰め */
    .stApp {
        background-color: #0e1117;
        color: #e0e0e0;
    }
    .block-container {
        padding-top: 0.3rem !important;
        padding-bottom: 0.2rem !important;
        padding-left: 0.4rem !important;
        padding-right: 0.4rem !important;
    }
    
    /* 横長ヘッダーカード */
    .status-card {
        background: linear-gradient(135deg, #161b22 0%, #0d1117 100%);
        border: 1px solid #30363d;
        border-radius: 8px;
        padding: 8px 12px;
        margin-bottom: 6px;
        display: flex;
        justify-content: space-between;
        align-items: center;
    }
    
    /* スコア＆現在値のスタイリッシュ表示 */
    .metric-container {
        background-color: #161b22;
        border: 1px solid #21262d;
        border-radius: 6px;
        padding: 4px 8px;
        text-align: center;
    }
    
    /* カスタムメトリック文字サイズ */
    div[data-testid="stMetricValue"] {
        font-family: 'Courier New', Courier, monospace;
        font-size: 1.1rem !important;
        font-weight: bold;
    }
    div[data-testid="stMetricLabel"] {
        font-size: 0.7rem !important;
        color: #8b949e;
    }

    /* ボタンのクールなカスタマイズ */
    .stButton>button {
        width: 100%;
        height: 2.2rem;
        font-weight: 700;
        font-size: 0.85rem;
        border-radius: 6px;
        border: 1px solid #30363d;
        background-color: #21262d;
        color: #c9d1d9;
        transition: all 0.2s;
    }
    .stButton>button:hover {
        border-color: #58a6ff;
        color: #58a6ff;
    }
    
    /* ディバイダーの簡略化 */
    hr {
        margin: 4px 0 !important;
        border-color: #21262d !important;
    }
    </style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------
# 2. セッション状態の初期化
# ---------------------------------------------------------
if "trade_history" not in st.session_state:
    st.session_state.trade_history = []
if "auto_trade_enabled" not in st.session_state:
    st.session_state.auto_trade_enabled = False
if "position" not in st.session_state:
    st.session_state.position = None  
if "total_pnl" not in st.session_state:
    st.session_state.total_pnl = 0.0

time_interval = 3

# ---------------------------------------------------------
# 3. ニュース ＆ センチメント自動取得関数
# ---------------------------------------------------------
@st.cache_data(ttl=300)
def fetch_news_sentiment():
    keywords = urllib.parse.quote("ドル円 OR FX OR FRB")
    url = f"https://news.google.com/rss/search?q={keywords}&hl=ja&gl=JP&ceid=JP:ja"
    sentiment_score = 0
    try:
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            html = response.read()
            root = ET.fromstring(html)
            for item in root.findall('.//item')[:5]:
                title = item.find('title').text
                if title:
                    if any(k in title for k in ["利上げ", "タカ派", "ドル高", "円安進む", "米金利上昇", "買われる"]):
                        sentiment_score += 8
                    if any(k in title for k in ["利下げ", "ハト派", "ドル安", "円高進む", "介入警戒", "米金利低下", "売られる"]):
                        sentiment_score -= 8
        sentiment_score = max(-25, min(25, sentiment_score))
    except Exception:
        sentiment_score = 0
    return sentiment_score

# ---------------------------------------------------------
# 4. サイドバー：自動売買設定
# ---------------------------------------------------------
st.sidebar.header("⚙️ システム設定")
st.session_state.auto_trade_enabled = st.sidebar.toggle(
    "🤖 自動売買モード", 
    value=st.session_state.auto_trade_enabled
)
trade_lot = st.sidebar.number_input("Lot", value=2.0, min_value=1.0, max_value=100.0, step=1.0)
manual_bias = st.sidebar.slider("センチメント補正 (pt)", -20, 20, 0, step=5)

spread_pips = 0.2
spread_yen = spread_pips / 100.0
tp1_target_yen = 0.03

# ---------------------------------------------------------
# 5. データ取得 ＆ 指標算出
# ---------------------------------------------------------
@st.cache_data(ttl=2)
def get_usd_jpy_data():
    ticker = yf.Ticker("JPY=X")
    df_1m = ticker.history(period="1d", interval="1m")
    df_5m = ticker.history(period="5d", interval="5m")
    return df_1m, df_5m

try:
    df_1m, df_5m = get_usd_jpy_data()
    auto_news_score = fetch_news_sentiment()
    
    if df_1m.empty or df_5m.empty:
        st.error("⚠️ データ取得待機中...")
        st.stop()
        
    current_price = df_1m['Close'].iloc[-1]
    current_time_str = df_1m.index[-1].strftime('%H:%M:%S')
    
    bid_price = current_price
    ask_price = current_price + spread_yen
    
    df_1m['SMA_5'] = df_1m['Close'].rolling(window=5).mean()
    df_1m['SMA_20'] = df_1m['Close'].rolling(window=20).mean()
    df_5m['Resist_Wall'] = df_5m['High'].rolling(window=20).max()
    df_5m['Support_Wall'] = df_5m['Low'].rolling(window=20).min()
    
    delta = df_1m['Close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / loss
    df_1m['RSI'] = 100 - (100 / (1 + rs))
    
    latest_1m = df_1m.iloc[-1]
    latest_5m = df_5m.iloc[-1]

    # スコア計算
    score = 0
    combined_news_score = auto_news_score + manual_bias
    score += combined_news_score

    day_high = df_1m['High'].max()
    is_intervention_risk = (current_price > 155.0) or ((day_high - current_price) < 0.20 and current_price > 150.0)
    if is_intervention_risk:
        score -= 20

    rsi_val = latest_1m['RSI'] if pd.notnull(latest_1m['RSI']) else 50
    if rsi_val > 75:
        score -= 15
    elif rsi_val < 25:
        score += 15

    if latest_1m['SMA_5'] > latest_1m['SMA_20']:
        score += 10
    else:
        score -= 10

    dist_to_resist = latest_5m['Resist_Wall'] - current_price
    dist_to_support = current_price - latest_5m['Support_Wall']
    
    if dist_to_support < 0.05:
        score += 25
    elif dist_to_resist < 0.05:
        score -= 25

    # シグナル＆カラーリング
    if score >= 35:
        signal_type = "STRONG_BUY"
        sig_badge = "🟢 STRONG BUY"
    elif 10 <= score < 35:
        signal_type = "BUY"
        sig_badge = "🔵 BUY"
    elif -10 < score < 10:
        signal_type = "NEUTRAL"
        sig_badge = "⚪ NEUTRAL"
    elif -35 < score <= -10:
        signal_type = "SELL"
        sig_badge = "🟠 SELL"
    else:
        signal_type = "STRONG_SELL"
        sig_badge = "🔴 STRONG SELL"

    # -----------------------------------------------------
    # 6. 自動売買・損益・損切り判定処理
    # -----------------------------------------------------
    unrealized_pnl_yen = 0.0
    unrealized_pips = 0.0
    
    if st.session_state.position is not None:
        pos = st.session_state.position
        if pos['side'] == 'BUY':
            unrealized_pnl_yen = (bid_price - pos['price']) * (pos['current_lot'] * 10000)
            unrealized_pips = (bid_price - pos['price']) * 100
        elif pos['side'] == 'SELL':
            unrealized_pnl_yen = (pos['price'] - ask_price) * (pos['current_lot'] * 10000)
            unrealized_pips = (pos['price'] - ask_price) * 100

    # 🛡️ 壁ブレイク自動損切り
    if st.session_state.position is not None:
        pos = st.session_state.position
        if pos['side'] == 'BUY' and bid_price < latest_5m['Support_Wall']:
            st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "🚨 損切(下値壁割れ)", "約定": f"¥{bid_price:.3f}", "数量": f"{pos['current_lot']}Lot", "損益": f"¥{unrealized_pnl_yen:+,.0f}"})
            st.session_state.position = None
            st.toast("🚨【壁ブレイク損切り】サポート下割れ")
            st.rerun()
        elif pos['side'] == 'SELL' and ask_price > latest_5m['Resist_Wall']:
            st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "🚨 損切(上値壁抜け)", "約定": f"¥{ask_price:.3f}", "数量": f"{pos['current_lot']}Lot", "損益": f"¥{unrealized_pnl_yen:+,.0f}"})
            st.session_state.position = None
            st.toast("🚨【壁ブレイク損切り】レジスタンス上抜け")
            st.rerun()

    # 自動売買・利確処理
    if st.session_state.auto_trade_enabled:
        if st.session_state.position is not None and not st.session_state.position['tp1_hit']:
            pos = st.session_state.position
            half_lot = pos['initial_lot'] / 2.0
            if pos['side'] == 'BUY' and bid_price >= (pos['price'] + tp1_target_yen):
                profit = (bid_price - pos['price']) * (half_lot * 10000)
                st.session_state.total_pnl += profit
                st.session_state.position['current_lot'] -= half_lot
                st.session_state.position['tp1_hit'] = True
                st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "🤖 半益確(BUY)", "約定": f"¥{bid_price:.3f}", "数量": f"{half_lot}Lot", "損益": f"¥{profit:+,.0f}"})
                st.toast("🤖【分割決済】+3pips利確")
            elif pos['side'] == 'SELL' and ask_price <= (pos['price'] - tp1_target_yen):
                profit = (pos['price'] - ask_price) * (half_lot * 10000)
                st.session_state.total_pnl += profit
                st.session_state.position['current_lot'] -= half_lot
                st.session_state.position['tp1_hit'] = True
                st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "🤖 半益確(SELL)", "約定": f"¥{ask_price:.3f}", "数量": f"{half_lot}Lot", "損益": f"¥{profit:+,.0f}"})
                st.toast("🤖【分割決済】+3pips利確")

        if signal_type == "STRONG_BUY" and (st.session_state.position is None or st.session_state.position['side'] == 'SELL'):
            if st.session_state.position is not None:
                st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.position = {'side': 'BUY', 'price': ask_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "🤖 自動買い", "約定": f"¥{ask_price:.3f}", "数量": f"{trade_lot}Lot", "損益": "保有中"})
            st.toast(f"🤖【自動買い】¥{ask_price:.3f}")
        elif signal_type == "STRONG_SELL" and (st.session_state.position is None or st.session_state.position['side'] == 'BUY'):
            if st.session_state.position is not None:
                st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.position = {'side': 'SELL', 'price': bid_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "🤖 自動売り", "約定": f"¥{bid_price:.3f}", "数量": f"{trade_lot}Lot", "損益": "保有中"})
            st.toast(f"🤖【自動売り】¥{bid_price:.3f}")

    # -----------------------------------------------------
    # 7. クール＆スマート 横長ダッシュボードUI
    # -----------------------------------------------------
    
    # 【最上段】タイトル ＆ シグナルバッジ（横1ライン）
    head_col1, head_col2 = st.columns([2.2, 1.8])
    head_col1.markdown(f"**⚡ USD/JPY 隊長式** `[{current_time_str}]`")
    head_col2.markdown(f"<div style='text-align:right; font-weight:bold; font-size:0.95rem;'>{sig_badge}</div>", unsafe_allow_html=True)

    # 【2段目】横4連メトリックカード（均等スリム配置）
    pos_text = "NONE"
    if st.session_state.position:
        side_str = "BUY" if st.session_state.position['side'] == 'BUY' else "SELL"
        pos_text = f"{side_str}@{st.session_state.position['price']:.2f}"

    pnl_display = "¥0"
    if unrealized_pnl_yen > 0:
        pnl_display = f"+¥{unrealized_pnl_yen:,.0f}"
    elif unrealized_pnl_yen < 0:
        pnl_display = f"-¥{abs(unrealized_pnl_yen):,.0f}"

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("RATE", f"¥{ask_price:.2f}")
    c2.metric("SCORE", f"{score:+d}p")
    c3.metric("POS", pos_text)
    c4.metric("PNL", pnl_display)

    st.divider()

    # 【3段目】操作系アクションバー（横並びボタングループ）
    btn_c1, btn_c2, btn_c3 = st.columns([1, 1, 1.2])
    if btn_c1.button("🟢 BUY"):
        st.session_state.position = {'side': 'BUY', 'price': ask_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
        st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "手動買い", "約定": f"¥{ask_price:.3f}", "数量": f"{trade_lot}Lot", "損益": "保有中"})
        st.rerun()

    if btn_c2.button("🔴 SELL"):
        st.session_state.position = {'side': 'SELL', 'price': bid_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
        st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "手動売り", "約定": f"¥{bid_price:.3f}", "数量": f"{trade_lot}Lot", "損益": "保有中"})
        st.rerun()

    if btn_c3.button("⚡ CLOSE"):
        if st.session_state.position is not None:
            pnl = unrealized_pnl_yen
            st.session_state.total_pnl += pnl
            close_price = bid_price if st.session_state.position['side'] == 'BUY' else ask_price
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "手動決済", "約定": f"¥{close_price:.3f}", "数量": f"{st.session_state.position['current_lot']}Lot", "損益": f"¥{pnl:+,.0f}"})
            st.session_state.position = None
            st.rerun()

    # 【4段目】ダークテーマ1分足チャート（スタイリッシュ・高画質）
    chart_df = df_1m[['Close']].tail(35).copy()
    chart_df['RESIST'] = latest_5m['Resist_Wall']
    chart_df['SUPPORT'] = latest_5m['Support_Wall']
    chart_df = chart_df.reset_index()

    y_min = current_price - 0.10
    y_max = current_price + 0.10
    
    melted_df = chart_df.melt(id_vars=['Datetime'], value_vars=['Close', 'RESIST', 'SUPPORT'], 
                              var_name='Indicator', value_name='Price')
    
    chart = alt.Chart(melted_df).mark_line(strokeWidth=2).encode(
        x=alt.X('Datetime:T', title=None, axis=alt.Axis(format='%H:%M', grid=False, labelAngle=0, labelColor='#8b949e')),
        y=alt.Y('Price:Q', scale=alt.Scale(domain=[y_min, y_max]), title=None, axis=alt.Axis(format='.2f', gridColor='#21262d', labelColor='#8b949e')),
        color=alt.Color('Indicator:N', legend=alt.Legend(orient='top', title=None, labelColor='#c9d1d9'),
                        scale=alt.Scale(domain=['Close', 'RESIST', 'SUPPORT'], range=['#58a6ff', '#f85149', '#3fb950']))
    ).properties(height=180, background='transparent').interactive(bind_y=False)

    st.altair_chart(chart, use_container_width=True)

    # 【最下段】壁ライン＆累計損益ステータスバー
    st.markdown(
        f"<div style='font-size:0.75rem; color:#8b949e; display:flex; justify-content:space-between; background-color:#161b22; padding:4px 8px; border-radius:4px;'>"
        f"<span>🧱 上値: <b>¥{latest_5m['Resist_Wall']:.3f}</b></span>"
        f"<span>🛡️ 下値: <b>¥{latest_5m['Support_Wall']:.3f}</b></span>"
        f"<span>TOTAL: <b style='color:#58a6ff;'>¥{st.session_state.total_pnl:+,.0f}</b></span>"
        f"</div>",
        unsafe_allow_html=True
    )

    # 取引履歴（折りたたみ）
    with st.expander("📋 LOG"):
        if len(st.session_state.trade_history) > 0:
            st.dataframe(pd.DataFrame(st.session_state.trade_history), use_container_width=True, hide_index=True)
            if st.button("🗑️ CLEAR"):
                st.session_state.trade_history = []
                st.session_state.position = None
                st.session_state.total_pnl = 0.0
                st.rerun()

except Exception as e:
    st.error(f"SYSTEM ERROR: {e}")

# 自動更新
time.sleep(time_interval)
st.rerun()