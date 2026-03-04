from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Deque, Dict, List
from collections import deque

from ..polymarket.models import Market, OHLCBar, Order, OrderBook, OrderSide, Position
from .base import BaseStrategy, StrategyConfig


@dataclass
class VolatilityMarketParams:
    market_id: str
    lookback_minutes: int
    volatility_threshold: float


@dataclass
class VolatilityConfig(StrategyConfig):
    target_position_scale: float
    max_trade_size: float
    per_market_params: Dict[str, VolatilityMarketParams]


class VolatilityRebalancerStrategy(BaseStrategy):
    """
    Simple volatility-based rebalancing strategy.

    - Computes recent realized volatility per market (using synthetic OHLC from order book proxies).
    - Adjusts positions when volatility rises above a threshold.
    """

    def __init__(self, config: VolatilityConfig) -> None:
        super().__init__(config)
        self._price_history: Dict[str, Deque[tuple[datetime, float]]] = {
            m: deque(maxlen=256) for m in config.markets
        }
        self._latest_positions: Dict[str, Position] = {}

    @property
    def v_config(self) -> VolatilityConfig:
        return self.config  # type: ignore[return-value]

    def on_market_data(
        self,
        market: Market,
        order_book: OrderBook,
        positions: Dict[str, Position],
        now: datetime,
    ) -> None:
        mid = (
            (order_book.bids[0].price + order_book.asks[0].price) / 2.0
            if order_book.bids and order_book.asks
            else None
        )
        if mid is None:
            return

        self._price_history[market.id].append((now, mid))
        self._latest_positions = positions

    def on_fill(self, fill: Dict[str, object]) -> None:  # noqa: D401
        """Fills are reflected via portfolio; no local state needed."""

    def _realized_vol(self, market_id: str, lookback_minutes: int, now: datetime) -> float:
        history = self._price_history.get(market_id)
        if not history or len(history) < 2:
            return 0.0
        cutoff = now - timedelta(minutes=lookback_minutes)
        returns: List[float] = []
        prev_price: float | None = None
        for ts, price in history:
            if ts < cutoff:
                continue
            if prev_price is not None and prev_price > 0:
                returns.append((price - prev_price) / prev_price)
            prev_price = price
        if not returns:
            return 0.0
        mean = sum(returns) / len(returns)
        var = sum((r - mean) ** 2 for r in returns) / len(returns)
        return var**0.5

    def generate_orders(self) -> List[Order]:
        orders: List[Order] = []
        now = datetime.utcnow()
        for market_id in self.subscribed_markets:
            params = self.v_config.per_market_params.get(market_id)
            if not params:
                continue

            vol = self._realized_vol(market_id, params.lookback_minutes, now)
            if vol < params.volatility_threshold:
                continue

            position = self._latest_positions.get(market_id)
            current_size = position.size if position else 0.0  # type: ignore[union-attr]
            target_size = self.v_config.target_position_scale * vol
            diff = target_size - current_size
            if abs(diff) < 1e-6:
                continue

            trade_size = max(-self.v_config.max_trade_size, min(self.v_config.max_trade_size, diff))
            side = OrderSide.BUY if trade_size > 0 else OrderSide.SELL

            # Placeholder outcome mapping; align with real outcome ids in production.
            outcome_id = market_id
            mid_price = (
                self._price_history[market_id][-1][1] if self._price_history.get(market_id) else 0.5
            )

            orders.append(
                Order(
                    market_id=market_id,
                    outcome_id=outcome_id,
                    side=side,
                    price=mid_price,
                    size=abs(trade_size),
                )
            )
        return orders

