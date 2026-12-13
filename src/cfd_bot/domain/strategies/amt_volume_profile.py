from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

from cfd_bot.domain.models import OrderSide, SymbolSpec, TradeSignal
from cfd_bot.domain.strategies.base import BaseStrategy, StrategyParamSpec
from cfd_bot.domain.strategies.lorentzian_ml import compute_atr_array
from cfd_bot.domain.strategies.structural_poc import _row_volume


def compute_volume_profile_levels(
    high: np.ndarray,
    low: np.ndarray,
    vol: np.ndarray,
    num_bins: int = 24,
    value_area_pct: float = 0.70,
    min_tick: float = 1e-5,
) -> Optional[tuple[float, float, float]]:
    """
    Computes (val, poc, vah) from OHLCV arrays using proportional bin-overlap distribution.

    Expands outward from the Point of Control (POC) bin until cumulative volume reaches
    `value_area_pct` of total window volume.
    """
    if len(high) == 0:
        return None

    range_high = float(np.max(high))
    range_low = float(np.min(low))
    total_range = range_high - range_low
    if total_range <= min_tick:
        return None

    bins = max(5, int(num_bins))
    bin_h = total_range / bins
    box_edges = range_low + np.arange(bins, dtype=float) * bin_h
    box_tops = box_edges + bin_h

    clipped_v = np.maximum(1.0, vol.astype(float))
    bar_rng = np.maximum(high - low, min_tick)
    overlaps = np.maximum(
        0.0,
        np.minimum(box_tops[None, :], high[:, None]) - np.maximum(box_edges[None, :], low[:, None]),
    )
    vol_dist = np.sum(overlaps * (clipped_v / bar_rng)[:, None], axis=0)

    total_vol = float(np.sum(vol_dist))
    if total_vol <= 0.0:
        return None

    poc_idx = int(np.argmax(vol_dist))
    poc_price = float(box_edges[poc_idx] + bin_h * 0.5)

    target_vol = total_vol * min(0.95, max(0.30, float(value_area_pct)))
    cum_vol = float(vol_dist[poc_idx])
    lo_idx = poc_idx
    hi_idx = poc_idx

    while cum_vol < target_vol and (lo_idx > 0 or hi_idx < bins - 1):
        up_vol = float(vol_dist[hi_idx + 1]) if hi_idx + 1 < bins else -1.0
        dn_vol = float(vol_dist[lo_idx - 1]) if lo_idx - 1 >= 0 else -1.0
        if up_vol >= dn_vol and hi_idx + 1 < bins:
            hi_idx += 1
            cum_vol += up_vol
        elif lo_idx - 1 >= 0:
            lo_idx -= 1
            cum_vol += dn_vol
        else:
            break

    val_price = float(box_edges[lo_idx])
    vah_price = float(box_tops[hi_idx])
    return (val_price, poc_price, vah_price)


class AMTVolumeProfileStrategy(BaseStrategy):
    """
    Auction Market Theory (AMT) Volume Profile strategy for MT5 CFDs.

    Computes a strictly causal rolling Volume Profile (VAL, POC, VAH) from prior closed bars
    and detects two market regimes:
    - Balance (Failed Auction / Mean Reversion): price probes beyond VAH/VAL and rejects back
      inside with tick-volume absorption, targeting a move back toward POC.
    - Imbalance (Initiative Breakout): price closes decisively beyond VAH/VAL with volume
      expansion, trading in the direction of the new value discovery.
    """

    def __init__(
        self,
        regime_mode: int = 0,
        profile_lookback_bars: int = 144,
        profile_bins: int = 24,
        value_area_pct: float = 0.70,
        vol_avg_period: int = 20,
        min_vol_ratio: float = 1.1,
        breakout_vol_ratio: float = 1.5,
        rejection_wick_ratio: float = 1.2,
        trade_start_hour_utc: int = 12,
        trade_end_hour_utc: int = 21,
        sl_atr_multiplier: float = 1.8,
        tp_rr_multiplier: float = 1.6,
    ) -> None:
        self.regime_mode = int(regime_mode)
        self.profile_lookback_bars = max(20, int(profile_lookback_bars))
        self.profile_bins = max(5, int(profile_bins))
        self.value_area_pct = float(value_area_pct)
        self.vol_avg_period = max(5, int(vol_avg_period))
        self.min_vol_ratio = float(min_vol_ratio)
        self.breakout_vol_ratio = float(breakout_vol_ratio)
        self.rejection_wick_ratio = float(rejection_wick_ratio)
        self.trade_start_hour_utc = int(trade_start_hour_utc)
        self.trade_end_hour_utc = int(trade_end_hour_utc)
        self.sl_atr_multiplier = float(sl_atr_multiplier)
        self.tp_rr_multiplier = float(tp_rr_multiplier)

    @property
    def name(self) -> str:
        return "AMTVolumeProfile"

    @property
    def display_name_th(self) -> str:
        return "AMT Volume Profile (VAH / VAL / POC)"

    @property
    def description_th(self) -> str:
        return (
            "ระบบ Auction Market Theory (AMT) คำนวณกรอบ Volume Profile (VAL, POC, VAH) แบบ Causal "
            "แยกสภาวะ Balance (Failed Auction เด้งกลับหา POC) และ Imbalance (Breakout พร้อม Volume พุ่ง)"
        )

    @property
    def recommended_timeframe(self) -> str:
        return "M5"

    @property
    def recommended_history_bars(self) -> int:
        return max(250, self.profile_lookback_bars + self.vol_avg_period + 30)

    @classmethod
    def get_param_specs(cls) -> list[StrategyParamSpec]:
        return [
            StrategyParamSpec(
                key="regime_mode",
                label_th="โหมดตลาด AMT",
                hint_th="0=ทั้ง Balance & Imbalance, 1=เฉพาะ Balance (เด้งขอบ VAH/VAL), 2=เฉพาะ Imbalance (เบรกกรอบ)",
                kind="int",
                default=0,
                min_val=0,
                max_val=2,
                step=1,
                options=(
                    {"value": 0, "label": "Balance + Imbalance (ครบทั้ง 2 โหมด)"},
                    {"value": 1, "label": "Balance Only (Failed Auction Mean Reversion)"},
                    {"value": 2, "label": "Imbalance Only (Initiative Breakout)"},
                ),
                recommended_th="0 (ครบทั้ง 2 โหมด)",
            ),
            StrategyParamSpec(
                key="profile_lookback_bars",
                label_th="จำนวนแท่งคำนวณ Volume Profile",
                hint_th="จำนวนแท่งย้อนหลังสำหรับสร้างกรอบ VAH/VAL/POC (M5: 144 แท่ง = 12 ชม., 288 แท่ง = 24 ชม.)",
                kind="int",
                default=144,
                min_val=24,
                max_val=576,
                step=12,
                recommended_th="144 (12 ชม. บน M5)",
            ),
            StrategyParamSpec(
                key="profile_bins",
                label_th="ความละเอียดช่องราคา (Bins)",
                hint_th="จำนวนระดับราคาที่แบ่งเพื่อคำนวณการกระจาย Volume",
                kind="int",
                default=24,
                min_val=10,
                max_val=60,
                step=2,
                recommended_th="24",
            ),
            StrategyParamSpec(
                key="value_area_pct",
                label_th="สัดส่วน Value Area",
                hint_th="สัดส่วน Volume รอบ POC สำหรับตีกรอบ VAH/VAL (มาตรฐาน AMT คือ 0.70 หรือ 70%)",
                kind="float",
                default=0.70,
                min_val=0.50,
                max_val=0.85,
                step=0.05,
                recommended_th="0.70",
            ),
            StrategyParamSpec(
                key="vol_avg_period",
                label_th="คาบค่าเฉลี่ย Tick Volume",
                hint_th="จำนวนแท่งย้อนหลังสำหรับเทียบความแรงของ Tick Volume ปัจจุบัน",
                kind="int",
                default=20,
                min_val=5,
                max_val=60,
                step=5,
                recommended_th="20",
            ),
            StrategyParamSpec(
                key="min_vol_ratio",
                label_th="เกณฑ์ Volume Absorption (Balance)",
                hint_th="อัตราส่วน Tick Volume ขั้นต่ำเทียบค่าเฉลี่ยสำหรับสัญญาณ Failed Auction",
                kind="float",
                default=1.1,
                min_val=0.5,
                max_val=3.0,
                step=0.1,
                recommended_th="1.1",
            ),
            StrategyParamSpec(
                key="breakout_vol_ratio",
                label_th="เกณฑ์ Volume Breakout (Imbalance)",
                hint_th="อัตราส่วน Tick Volume ขั้นต่ำเทียบค่าเฉลี่ยสำหรับแท่งทะลุกรอบ VAH/VAL",
                kind="float",
                default=1.5,
                min_val=0.8,
                max_val=4.0,
                step=0.1,
                recommended_th="1.5",
            ),
            StrategyParamSpec(
                key="rejection_wick_ratio",
                label_th="สัดส่วนไส้เทียนปฏิเสธราคา",
                hint_th="ความยาวไส้เทียนเทียบเนื้อเทียนขั้นต่ำสำหรับยืนยัน Failed Auction",
                kind="float",
                default=1.2,
                min_val=0.3,
                max_val=3.0,
                step=0.1,
                recommended_th="1.2",
            ),
            StrategyParamSpec(
                key="trade_start_hour_utc",
                label_th="ชั่วโมงเริ่มเทรด (UTC)",
                hint_th="0..23 (12 UTC = 19:00 น. ไทย; ใส่ค่าเท่ากับชั่วโมงหยุดเพื่อเทรด 24 ชม.)",
                kind="int",
                default=12,
                min_val=0,
                max_val=23,
                step=1,
                recommended_th="12 (ก่อนเปิดตลาดนิวยอร์ก)",
            ),
            StrategyParamSpec(
                key="trade_end_hour_utc",
                label_th="ชั่วโมงหยุดเทรด (UTC)",
                hint_th="0..23 (21 UTC = 04:00 น. ไทย; ใส่ค่าเท่ากับชั่วโมงเริ่มเพื่อเทรด 24 ชม.)",
                kind="int",
                default=21,
                min_val=0,
                max_val=23,
                step=1,
                recommended_th="21",
            ),
            StrategyParamSpec(
                key="sl_atr_multiplier",
                label_th="ระยะ Stop Loss (x ATR14)",
                hint_th="ระยะ Stop Loss อิง ATR14 เพื่อกันการสะบัดของดัชนี/ทองคำ",
                kind="float",
                default=1.8,
                min_val=0.8,
                max_val=4.0,
                step=0.1,
                recommended_th="1.8",
            ),
            StrategyParamSpec(
                key="tp_rr_multiplier",
                label_th="สัดส่วน Take Profit (R:R)",
                hint_th="อัตราส่วน TP เทียบระยะ SL (ขั้นต่ำควร >= 1.5 เพื่อผ่าน Net R:R หลังหัก Spread)",
                kind="float",
                default=1.6,
                min_val=1.0,
                max_val=4.0,
                step=0.1,
                recommended_th="1.6",
            ),
        ]

    def _min_required_bars(self) -> int:
        return max(self.profile_lookback_bars + 5, self.vol_avg_period + 15, 30)

    def _hour_allowed(self, hour_utc: int) -> bool:
        start_h = self.trade_start_hour_utc
        end_h = self.trade_end_hour_utc
        if start_h == end_h:
            return True
        if start_h < end_h:
            return start_h <= hour_utc < end_h
        return hour_utc >= start_h or hour_utc < end_h

    def _compute_feature_context(self, closed: pd.DataFrame) -> dict[str, Any]:
        o = closed["open"].to_numpy(dtype=float)
        h = closed["high"].to_numpy(dtype=float)
        l = closed["low"].to_numpy(dtype=float)
        c = closed["close"].to_numpy(dtype=float)
        v = _row_volume(closed)
        times = pd.to_datetime(closed["time"], utc=True)
        hours = times.dt.hour.to_numpy(dtype=int)
        atr14 = compute_atr_array(h, l, c, 14)

        vol_ma = (
            pd.Series(v)
            .rolling(self.vol_avg_period, min_periods=self.vol_avg_period)
            .mean()
            .shift(1)
            .to_numpy(dtype=float)
        )

        return {
            "n": len(closed),
            "o": o,
            "h": h,
            "l": l,
            "c": c,
            "v": v,
            "vol_ma": vol_ma,
            "hours": hours,
            "atr14": atr14,
        }

    def precompute_backtest_context(self, closed_rates: pd.DataFrame) -> dict[str, Any]:
        if len(closed_rates) < self._min_required_bars():
            return {"n": 0}
        return self._compute_feature_context(closed_rates)

    def _evaluate_bar_signal(self, spec: SymbolSpec, ctx: dict[str, Any], next_idx: int) -> Optional[TradeSignal]:
        i = next_idx - 1
        n = int(ctx.get("n", 0))
        if n <= 0 or i < self._min_required_bars() or i >= n:
            return None

        if not self._hour_allowed(int(ctx["hours"][i])):
            return None

        atr_val = float(ctx["atr14"][i])
        vol_avg = float(ctx["vol_ma"][i])
        if np.isnan(atr_val) or np.isnan(vol_avg) or atr_val <= 0.0 or vol_avg <= 0.0:
            return None

        win_start = max(0, i - self.profile_lookback_bars)
        profile = compute_volume_profile_levels(
            high=ctx["h"][win_start:i],
            low=ctx["l"][win_start:i],
            vol=ctx["v"][win_start:i],
            num_bins=self.profile_bins,
            value_area_pct=self.value_area_pct,
            min_tick=max(spec.point, 1e-5),
        )
        if profile is None:
            return None

        val_price, poc_price, vah_price = profile
        o_i = float(ctx["o"][i])
        h_i = float(ctx["h"][i])
        l_i = float(ctx["l"][i])
        c_i = float(ctx["c"][i])
        v_i = float(ctx["v"][i])
        c_prev = float(ctx["c"][i - 1])

        vol_ratio = v_i / vol_avg
        bar_rng = max(h_i - l_i, max(spec.point, 1e-5))
        body = abs(c_i - o_i)
        eff_body = max(body, atr_val * 0.05)
        lower_wick = min(o_i, c_i) - l_i
        upper_wick = h_i - max(o_i, c_i)
        sim_delta = v_i * ((c_i - l_i) - (h_i - c_i)) / bar_rng

        sl_dist = atr_val * self.sl_atr_multiplier
        tp_dist = sl_dist * self.tp_rr_multiplier
        digits = spec.digits

        # 1) Balance Mode: Failed Auction / Rejection at VAL or VAH -> Mean Reversion toward POC
        if self.regime_mode in (0, 1):
            if (
                l_i < val_price
                and c_i > val_price
                and c_i < poc_price
                and c_i >= o_i
                and lower_wick >= eff_body * self.rejection_wick_ratio
                and vol_ratio >= self.min_vol_ratio
                and sim_delta > 0.0
            ):
                entry = float(spec.ask) if spec.ask > 0 else c_i
                final_sl = max(sl_dist, (entry - l_i) + atr_val * 0.25)
                final_tp = max(tp_dist, final_sl * self.tp_rr_multiplier)
                return TradeSignal(
                    symbol=spec.name,
                    side=OrderSide.BUY,
                    entry_price=round(entry, digits),
                    sl_price=round(entry - final_sl, digits),
                    tp_price=round(entry + final_tp, digits),
                    expected_hold_days=0.0,
                    atr=atr_val,
                    reason=(
                        f"AMT Balance BUY (Failed Auction VAL={val_price:.2f}, "
                        f"POC={poc_price:.2f}, Vol={vol_ratio:.1f}x)"
                    ),
                )

            if (
                h_i > vah_price
                and c_i < vah_price
                and c_i > poc_price
                and c_i <= o_i
                and upper_wick >= eff_body * self.rejection_wick_ratio
                and vol_ratio >= self.min_vol_ratio
                and sim_delta < 0.0
            ):
                entry = float(spec.bid) if spec.bid > 0 else c_i
                final_sl = max(sl_dist, (h_i - entry) + atr_val * 0.25)
                final_tp = max(tp_dist, final_sl * self.tp_rr_multiplier)
                return TradeSignal(
                    symbol=spec.name,
                    side=OrderSide.SELL,
                    entry_price=round(entry, digits),
                    sl_price=round(entry + final_sl, digits),
                    tp_price=round(entry - final_tp, digits),
                    expected_hold_days=0.0,
                    atr=atr_val,
                    reason=(
                        f"AMT Balance SELL (Failed Auction VAH={vah_price:.2f}, "
                        f"POC={poc_price:.2f}, Vol={vol_ratio:.1f}x)"
                    ),
                )

        # 2) Imbalance Mode: Initiative Breakout beyond VAH/VAL with volume expansion
        if self.regime_mode in (0, 2):
            if (
                c_prev <= vah_price
                and c_i > vah_price
                and c_i > o_i
                and body >= atr_val * 0.35
                and vol_ratio >= self.breakout_vol_ratio
                and sim_delta > 0.0
            ):
                entry = float(spec.ask) if spec.ask > 0 else c_i
                return TradeSignal(
                    symbol=spec.name,
                    side=OrderSide.BUY,
                    entry_price=round(entry, digits),
                    sl_price=round(entry - sl_dist, digits),
                    tp_price=round(entry + tp_dist, digits),
                    expected_hold_days=0.0,
                    atr=atr_val,
                    reason=(
                        f"AMT Imbalance BUY (Breakout VAH={vah_price:.2f}, "
                        f"POC={poc_price:.2f}, Vol={vol_ratio:.1f}x)"
                    ),
                )

            if (
                c_prev >= val_price
                and c_i < val_price
                and c_i < o_i
                and body >= atr_val * 0.35
                and vol_ratio >= self.breakout_vol_ratio
                and sim_delta < 0.0
            ):
                entry = float(spec.bid) if spec.bid > 0 else c_i
                return TradeSignal(
                    symbol=spec.name,
                    side=OrderSide.SELL,
                    entry_price=round(entry, digits),
                    sl_price=round(entry + sl_dist, digits),
                    tp_price=round(entry - tp_dist, digits),
                    expected_hold_days=0.0,
                    atr=atr_val,
                    reason=(
                        f"AMT Imbalance SELL (Breakout VAL={val_price:.2f}, "
                        f"POC={poc_price:.2f}, Vol={vol_ratio:.1f}x)"
                    ),
                )

        return None

    def generate_signal_from_context(
        self, spec: SymbolSpec, context: Any, next_bar_idx: int
    ) -> Optional[TradeSignal]:
        return self._evaluate_bar_signal(spec, context, next_bar_idx)

    def generate_signal(self, spec: SymbolSpec, rates: pd.DataFrame) -> Optional[TradeSignal]:
        if rates.empty or len(rates) < self._min_required_bars() + 2:
            return None
        closed = rates.iloc[:-1].reset_index(drop=True)
        ctx = self._compute_feature_context(closed)
        return self._evaluate_bar_signal(spec, ctx, len(closed))
