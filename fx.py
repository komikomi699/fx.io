import streamlit as st
import yfinance as yf
import pandas as pd
import time
import altair as alt
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET

# ---------------------------------------------------------
# 1. ページ基本設定（モバイル表示の最適化）
# ---------------------------------------------------------
st.set_page_config(
    page_title="USD/JPY 隊長式FX自動売買",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed"  # スマホ開いた時にサイドバーを畳んで見やすくする
)

# モバイル用CSS（余白調整とフォント・ボタンの見易さ強化）
st.markdown("""
    <style>
    .block-container {
        padding-top: 1rem;
        padding-bottom: 1rem;
        padding-left: 0.8rem;
        padding-right: 0.8rem;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.3rem !important;
    }
    .stButton>button {
        width: 100%;
        height: 3rem;
        font-weight: bold;
        font-size: 1.1rem;
        margin-bottom: 0.3rem;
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

st.title("⚡ USD/JPY 隊長式FX")
st.caption("【スマホ最適化版 ＆ リアルタイム情勢解析】")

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
st.sidebar.header("🤖 自動売買設定")

st.session_state.auto_trade_enabled = st.sidebar.toggle(
    "🤖 自動売買モード起動", 
    value=st.session_state.auto_trade_enabled
)

trade_lot = st.sidebar.number_input("取引数量 (Lot)", value=2.0, min_value=1.0, max_value=100.0, step=1.0)
manual_bias = st.sidebar.slider("手動センチメント補正 (pt)", -20, 20, 0, step=5)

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
    score_reasons = []

    combined_news_score = auto_news_score + manual_bias
    score += combined_news_score
    news_status_str = "ドル買い優勢" if combined_news_score > 0 else ("ドル売り優勢" if combined_news_score < 0 else "中立")
    score_reasons.append(f"📰 **情勢解析**: {news_status_str} ({combined_news_score:+d}pt)")

    day_high = df_1m['High'].max()
    is_intervention_risk = (current_price > 155.0) or ((day_high - current_price) < 0.20 and current_price > 150.0)
    if is_intervention_risk:
        score -= 20
        score_reasons.append("⚠️ **介入警戒エリア**: 円安牽制圧力 (-20pt)")

    rsi_val = latest_1m['RSI'] if pd.notnull(latest_1m['RSI']) else 50
    if rsi_val > 75:
        score -= 15
        score_reasons.append("😱 **FOMO過熱**: 短期的買われすぎ (-15pt)")
    elif rsi_val < 25:
        score += 15
        score_reasons.append("😭 **パニック売り**: 短期的売られすぎ (+15pt)")

    if latest_1m['SMA_5'] > latest_1m['SMA_20']:
        score += 10
        score_reasons.append("📈 **短期移動平均**: 上昇 (+10pt)")
    else:
        score -= 10
        score_reasons.append("📉 **短期移動平均**: 下落 (-10pt)")

    dist_to_resist = latest_5m['Resist_Wall'] - current_price
    dist_to_support = current_price - latest_5m['Support_Wall']
    
    if dist_to_support < 0.05:
        score += 25
        score_reasons.append("🛡️ **サポート壁接近**: 反発買い (+25pt)")
    elif dist_to_resist < 0.05:
        score -= 25
        score_reasons.append("🧱 **レジスタンス壁接近**: 反発売り (-25pt)")

    # シグナル
    if score >= 35:
        signal_type = "STRONG_BUY"
    elif 10 <= score < 35:
        signal_type = "BUY"
    elif -10 < score < 10:
        signal_type = "NEUTRAL"
    elif -35 < score <= -10:
        signal_type = "SELL"
    else:
        signal_type = "STRONG_SELL"

    # -----------------------------------------------------
    # 6. 自動売買処理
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
    # 7. スマホ最適化 UI表示
    # -----------------------------------------------------
    
    # 1. 重要指標 (スマホ表示では2列×2行に最適化)
    m_col1, m_col2 = st.columns(2)
    m_col1.metric("現在レート (Ask)", f"¥{ask_price:.3f}")
    m_col2.metric("総合スコア", f"{score:+d} pt")

    m_col3, m_col4 = st.columns(2)
    m_col3.metric("上値の壁", f"¥{latest_5m['Resist_Wall']:.3f}")
    m_col4.metric("下値の壁", f"¥{latest_5m['Support_Wall']:.3f}")

    st.divider()

    # 2. 売買判定シグナル
    if signal_type == "STRONG_BUY":
        st.success("🟢 **STRONG BUY（買い推奨）**")
    elif signal_type == "BUY":
        st.info("🔵 **BUY（打診買い）**")
    elif signal_type == "NEUTRAL":
        st.warning("⚪ **NEUTRAL（様子見）**")
    elif signal_type == "SELL":
        st.info("🟠 **SELL（打診売り）**")
    else:
        st.error("🔴 **STRONG SELL（売り推奨）**")

    # 根拠アコーディオン
    with st.expander("🔍 スコアの内訳を見る"):
        for reason in score_reasons:
            st.write(reason)

    st.divider()

    # 3. ポジション ＆ 損益状況
    st.subheader("💰 ポジション状況")
    
    pos_text = "なし"
    if st.session_state.position:
        side_str = "🟢 BUY" if st.session_state.position['side'] == 'BUY' else "🔴 SELL"
        tp_status = "(半益済)" if st.session_state.position['tp1_hit'] else ""
        pos_text = f"{side_str} @ ¥{st.session_state.position['price']:.3f} ({st.session_state.position['current_lot']}Lot) {tp_status}"

    pnl_display = "¥0"
    if unrealized_pnl_yen > 0:
        pnl_display = f"+¥{unrealized_pnl_yen:,.0f} (+{unrealized_pips:.1f}p)"
    elif unrealized_pnl_yen < 0:
        pnl_display = f"-¥{abs(unrealized_pnl_yen):,.0f} ({unrealized_pips:.1f}p)"

    p_col1, p_col2 = st.columns(2)
    p_col1.metric("保有ポジション", pos_text)
    p_col2.metric("含み損益", pnl_display)
    st.metric("累計確定損益", f"¥{st.session_state.total_pnl:+,.0f}")

    # 手動操作ボタン（スマホでタップしやすいように配置）
    btn_col1, btn_col2 = st.columns(2)
    if btn_col1.button("🟢 手動買い"):
        st.session_state.position = {'side': 'BUY', 'price': ask_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
        st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "手動買い", "約定": f"¥{ask_price:.3f}", "数量": f"{trade_lot}Lot", "損益": "保有中"})
        st.rerun()

    if btn_col2.button("🔴 手動売り"):
        st.session_state.position = {'side': 'SELL', 'price': bid_price, 'initial_lot': trade_lot, 'current_lot': trade_lot, 'tp1_hit': False}
        st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "手動売り", "約定": f"¥{bid_price:.3f}", "数量": f"{trade_lot}Lot", "損益": "保有中"})
        st.rerun()

    if st.button("⚡ 全決済"):
        if st.session_state.position is not None:
            pnl = unrealized_pnl_yen
            st.session_state.total_pnl += pnl
            close_price = bid_price if st.session_state.position['side'] == 'BUY' else ask_price
            st.session_state.trade_history.insert(0, {"時間": current_time_str, "売買": "手動決済", "約定": f"¥{close_price:.3f}", "数量": f"{st.session_state.position['current_lot']}Lot", "損益": f"¥{pnl:+,.0f}"})
            st.session_state.position = None
            st.rerun()

    st.divider()

    # 4. 1分足チャート & 壁
    st.subheader("📈 1分足チャート")
    chart_df = df_1m[['Close', 'SMA_5']].tail(40).copy()  # スマホ用に直近40本に絞り込んで見やすく
    chart_df['Resist_Wall'] = latest_5m['Resist_Wall']
    chart_df['Support_Wall'] = latest_5m['Support_Wall']
    chart_df = chart_df.reset_index()

    y_min = current_price - 0.12
    y_max = current_price + 0.12
    
    melted_df = chart_df.melt(id_vars=['Datetime'], value_vars=['Close', 'Resist_Wall', 'Support_Wall'], 
                              var_name='Indicator', value_name='Price')
    
    chart = alt.Chart(melted_df).mark_line().encode(
        x=alt.X('Datetime:T', title=None, axis=alt.Axis(format='%H:%M')),
        y=alt.Y('Price:Q', scale=alt.Scale(domain=[y_min, y_max]), title=None, axis=alt.Axis(format='.2f')),
        color=alt.Color('Indicator:N', legend=alt.Legend(orient='top', title=None),
                        scale=alt.Scale(domain=['Close', 'Resist_Wall', 'Support_Wall'], range=['#1f77b4', '#d62728', '#2ca02c']))
    ).properties(height=260).interactive(bind_y=False)  # スマホ画面にちょうどいい高さ

    st.altair_chart(chart, use_container_width=True)

    # 5. 取引履歴
    with st.expander("📋 取引履歴を確認する"):
        if len(st.session_state.trade_history) > 0:
            st.dataframe(pd.DataFrame(st.session_state.trade_history), use_container_width=True, hide_index=True)
            if st.button("🗑️ 履歴クリア"):
                st.session_state.trade_history = []
                st.session_state.position = None
                st.session_state.total_pnl = 0.0
                st.rerun()
        else:
            st.caption("履歴なし")

except Exception as e:
    st.error(f"データ処理エラー: {e}")

# 自動更新
time.sleep(time_interval)
st.rerun()