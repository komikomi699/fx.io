import streamlit as st
import yfinance as yf
import pandas as pd
import time
import altair as alt
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET

# ---------------------------------------------------------
# 1. ページ基本設定（縦画面・1画面完結UI）
# ---------------------------------------------------------
st.set_page_config(
    page_title="FX Mobile Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# 縦画面超圧縮CSS
st.markdown("""
    <style>
    /* 背景とフォント */
    .stApp {
        background-color: #0b0e14;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    
    /* 余白・間隔調整 */
    .block-container {
        padding: 0.3rem 0.5rem !important;
    }
    div[data-testid="stVerticalBlock"] > div {
        gap: 0.3rem !important;
    }
    header[data-testid="stHeader"] {
        display: none;
    }

    /* 超高密度グリッドカード */
    .stat-card {
        background: #161b22;
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 8px;
        padding: 6px 10px;
        text-align: center;
    }
    .stat-label {
        font-size: 0.65rem;
        color: #8b949e;
        font-weight: 600;
        text-transform: uppercase;
        margin-bottom: 2px;
    }
    .stat-value {
        font-size: 1.05rem;
        font-weight: 700;
        letter-spacing: -0.02em;
        color: #f0f6fc;
    }

    /* ★スマホの縦画面でもボタンを強制的に横一列に並べる指定★ */
    [data-testid="column"] {
        width: 33.33% !important;
        flex: 1 1 33.33% !important;
        min-width: 0px !important;
    }

    /* ボタンの最適化 */
    .stButton>button {
        width: 100% !important;
        border-radius: 8px;
        height: 2.8rem;
        font-weight: 700;
        font-size: 0.85rem !important; /* スマホ用に文字サイズ調整 */
        padding: 0px !important;
        border: none;
        transition: all 0.15s ease;
    }
    
    /* ボタン色指定 */
    div.row-widget.stButton:nth-child(1) > button {
        background: #238636 !important;
        color: #ffffff !important;
    }
    div.row-widget.stButton:nth-child(2) > button {
        background: #da3633 !important;
        color: #ffffff !important;
    }
    div.row-widget.stButton:nth-child(3) > button {
        background: #21262d !important;
        color: #c9d1d9 !important;
        border: 1px solid rgba(255,255,255,0.15) !important;
    }

    /* チャートの上の余白指定 */
    .chart-spacer {
        margin-top: 14px;
        margin-bottom: 4px;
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
# 3. ニュース ＆ センチメント自動取得
# ---------------------------------------------------------
@st.cache_data(ttl=300)
def fetch_news_sentiment():
    keywords = urllib.parse.quote("ドル円 OR FX OR FRB")
    url = f"https://news.google.com/rss/search?q={keywords}&hl=ja&gl=JP&ceid=JP:ja"
    sentiment_score = 0
    try:
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0'}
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
# 4. サイドバー設定
# ---------------------------------------------------------
st.sidebar.title("Settings")
st.session_state.auto_trade_enabled = st.sidebar.toggle("自動売買", value=st.session_state.auto_trade_enabled)
trade_lot = st.sidebar.number_input("ロット数", value=2.0, min_value=1.0, max_value=100.0, step=1.0)
manual_bias = st.sidebar.slider("センチメント補正", -20, 20, 0, step=5)

spread_pips = 0.2
spread_yen = spread_pips / 100.0

# ---------------------------------------------------------
# 5. データ取得 ＆ 計算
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
        st.info("データ取得中...")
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
    score = auto_news_score + manual_bias

    day_high = df_1m['High'].max()
    if (current_price > 155.0) or ((day_high - current_price) < 0.20 and current_price > 150.0):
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

    # シグナル判定
    if score >= 35:
        signal_label = "強力買い"
        signal_color = "#3fb950"
    elif 10 <= score < 35:
        signal_label = "買い推奨"
        signal_color = "#58a6ff"
    elif -10 < score < 10:
        signal_label = "様子見"
        signal_color = "#8b949e"
    elif -35 < score <= -10:
        signal_label = "売り推奨"
        signal_color = "#d29922"
    else:
        signal_label = "強力売り"
        signal_color = "#f85149"

    # -----------------------------------------------------
    # 6. ポジション計算 ＆ 自動取引ロジック
    # -----------------------------------------------------
    unrealized_pnl_yen = 0.0
    if st.session_state.position is not None:
        pos = st.session_state.position
        if pos['side'] == 'BUY':
            unrealized_pnl_yen = (bid_price - pos['price']) * (pos['current_lot'] * 10000)
        elif pos['side'] == 'SELL':
            unrealized_pnl_yen = (pos['price'] - ask_price) * (pos['current_lot'] * 10000)

    # 壁割れ損切り（手動・自動共通）
    if st.session_state.position is not None:
        pos = st.session_state.position
        if pos['side'] == 'BUY' and bid_price < latest_5m['Support_Wall']:
            st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "損切", "価格": f"¥{bid_price:.3f}", "損益": f"¥{unrealized_pnl_yen:+,.0f}"})
            st.session_state.position = None
            st.rerun()
        elif pos['side'] == 'SELL' and ask_price > latest_5m['Resist_Wall']:
            st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "損切", "価格": f"¥{ask_price:.3f}", "損益": f"¥{unrealized_pnl_yen:+,.0f}"})
            st.session_state.position = None
            st.rerun()

    # 自動売買エントリー ＆ 利益確定ロジック
    if st.session_state.auto_trade_enabled:
        if st.session_state.position is None:
            if score >= 35:
                st.session_state.position = {'side': 'BUY', 'price': ask_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
                st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "自動買", "価格": f"¥{ask_price:.3f}", "損益": "保有中"})
                st.rerun()
            elif score <= -35:
                st.session_state.position = {'side': 'SELL', 'price': bid_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
                st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "自動売", "価格": f"¥{bid_price:.3f}", "損益": "保有中"})
                st.rerun()

        elif st.session_state.position is not None:
            pos = st.session_state.position
            if pos['side'] == 'BUY':
                if score <= -10 or unrealized_pnl_yen >= (trade_lot * 1000):
                    st.session_state.total_pnl += unrealized_pnl_yen
                    st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "自動利確", "価格": f"¥{bid_price:.3f}", "損益": f"¥{unrealized_pnl_yen:+,.0f}"})
                    st.session_state.position = None
                    st.rerun()
            elif pos['side'] == 'SELL':
                if score >= 10 or unrealized_pnl_yen >= (trade_lot * 1000):
                    st.session_state.total_pnl += unrealized_pnl_yen
                    st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "自動利確", "価格": f"¥{ask_price:.3f}", "損益": f"¥{unrealized_pnl_yen:+,.0f}"})
                    st.session_state.position = None
                    st.rerun()

    # -----------------------------------------------------
    # 7. レイアウト表示
    # -----------------------------------------------------

    # 【1】トップヘッダー
    auto_status = "🤖 ON" if st.session_state.auto_trade_enabled else "👤 OFF"
    st.markdown(
        f"<div style='display:flex; justify-content:space-between; align-items:center; background:#161b22; padding:6px 12px; border-radius:8px; border:1px solid rgba(255,255,255,0.08);'>"
        f"<div><strong style='font-size:1.1rem; color:#f0f6fc;'>USD/JPY</strong> <span style='font-size:0.75rem; color:#8b949e;'>{current_time_str} [{auto_status}]</span></div>"
        f"<div style='font-weight:bold; color:{signal_color}; font-size:0.95rem;'>● {signal_label}</div>"
        f"</div>",
        unsafe_allow_html=True
    )

    # 【2】数値パネル（2x2）
    pos_info = "なし"
    if st.session_state.position:
        pos_info = f"{st.session_state.position['side']}@{st.session_state.position['price']:.2f}"
        
    pnl_color_str = "#3fb950" if unrealized_pnl_yen > 0 else "#f85149" if unrealized_pnl_yen < 0 else "#8b949e"

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown(
            f"<div class='stat-card'>"
            f"<div class='stat-label'>現在レート</div>"
            f"<div class='stat-value'>¥{ask_price:.2f}</div>"
            f"</div>",
            unsafe_allow_html=True
        )
        st.markdown(
            f"<div class='stat-card' style='margin-top:4px;'>"
            f"<div class='stat-label'>保有状況</div>"
            f"<div class='stat-value' style='font-size:0.9rem;'>{pos_info}</div>"
            f"</div>",
            unsafe_allow_html=True
        )

    with col_b:
        st.markdown(
            f"<div class='stat-card'>"
            f"<div class='stat-label'>分析スコア</div>"
            f"<div class='stat-value'>{score:+d}</div>"
            f"</div>",
            unsafe_allow_html=True
        )
        st.markdown(
            f"<div class='stat-card' style='margin-top:4px;'>"
            f"<div class='stat-label'>含み損益</div>"
            f"<div class='stat-value' style='color:{pnl_color_str};'>¥{unrealized_pnl_yen:+,.0f}</div>"
            f"</div>",
            unsafe_allow_html=True
        )

    # 【3】クイック売買ボタン（縦画面固定で一列配置）
    b1, b2, b3 = st.columns(3)
    if b1.button("成行買"):
        st.session_state.position = {'side': 'BUY', 'price': ask_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
        st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "新規買", "価格": f"¥{ask_price:.3f}", "損益": "保有中"})
        st.rerun()

    if b2.button("成行売"):
        st.session_state.position = {'side': 'SELL', 'price': bid_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
        st.session_state.trade_history.insert(0, {"時間": current_time_str, "区分": "新規売", "価格": f"¥{bid_price:.3f}", "損益": "保有中"})
        st.rerun()

    if b3.button("全決済"):
        if st.session_state.position is not None:
            st.session_state.total_pnl += unrealized_pnl_yen
            st.session_state.position = None
            st.rerun()

    # チャート直前の余白
    st.markdown("<div class='chart-spacer'></div>", unsafe_allow_html=True)

    # 【4】ジャストサイズチャート (高さ160px)
    chart_df = df_1m[['Close']].tail(35).copy().reset_index()
    chart_df['Upper'] = latest_5m['Resist_Wall']
    chart_df['Lower'] = latest_5m['Support_Wall']

    melted = chart_df.melt(id_vars=['Datetime'], value_vars=['Close', 'Upper', 'Lower'], var_name='Line', value_name='Price')

    chart = alt.Chart(melted).mark_line(interpolate='monotone').encode(
        x=alt.X('Datetime:T', title=None, axis=alt.Axis(format='%H:%M', grid=False, labelColor='#8b949e', labelFontSize=9)),
        y=alt.Y('Price:Q', scale=alt.Scale(zero=False), title=None, axis=alt.Axis(gridColor='rgba(255,255,255,0.05)', labelColor='#8b949e', labelFontSize=9)),
        color=alt.Color('Line:N', legend=None, scale=alt.Scale(domain=['Close', 'Upper', 'Lower'], range=['#58a6ff', 'rgba(248, 81, 73, 0.5)', 'rgba(63, 185, 80, 0.5)'])),
        strokeWidth=alt.condition(alt.datum.Line == 'Close', alt.value(2.2), alt.value(1.0))
    ).properties(height=160, background='transparent')

    st.altair_chart(chart, use_container_width=True)

    # 【5】下部ステータスバー
    st.markdown(
        f"<div style='display:flex; justify-content:space-between; font-size:0.75rem; color:#8b949e; background:#161b22; padding:6px 10px; border-radius:6px; border:1px solid rgba(255,255,255,0.05);'>"
        f"<span>抵抗: <b style='color:#f85149;'>¥{latest_5m['Resist_Wall']:.2f}</b></span>"
        f"<span>支持: <b style='color:#3fb950;'>¥{latest_5m['Support_Wall']:.2f}</b></span>"
        f"<span>確定損益: <b style='color:#58a6ff;'>¥{st.session_state.total_pnl:+,.0f}</b></span>"
        f"</div>",
        unsafe_allow_html=True
    )

    # 取引履歴（下部アコーディオン）
    with st.expander("取引履歴 (LOG)"):
        if len(st.session_state.trade_history) > 0:
            st.dataframe(pd.DataFrame(st.session_state.trade_history), use_container_width=True, hide_index=True)

except Exception as e:
    st.error(f"読み込み中: {e}")

# 定期更新
time.sleep(time_interval)
st.rerun()