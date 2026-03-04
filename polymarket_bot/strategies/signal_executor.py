from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

import httpx
import yaml

from ..polymarket.models import Market, Order, OrderBook, OrderSide, Position
from .base import BaseStrategy, StrategyConfig


@dataclass
class SignalSourceConfig:
    kind: str  # "csv", "rest", or "mock"
    path: Optional[str] = None
    url: Optional[str] = None
    refresh_interval_seconds: int = 30


@dataclass
class SignalConfig(StrategyConfig):
    signal_source: SignalSourceConfig
    default_size: float


class SignalExecutorStrategy(BaseStrategy):
    """
    Strategy that turns external signals into orders.

    Signals are expected to be simple records giving desired direction and optionally
    confidence per market.
    """

    def __init__(self, config: SignalConfig) -> None:
        super().__init__(config)
        self._signals: Dict[str, Dict[str, float]] = {}  # market_id -> {"direction", "confidence"}
        self._last_refresh: Optional[datetime] = None

    @property
    def s_config(self) -> SignalConfig:
        return self.config  # type: ignore[return-value]

    def _maybe_refresh_signals(self, now: datetime) -> None:
        if (
            self._last_refresh
            and (now - self._last_refresh).total_seconds()
            < self.s_config.signal_source.refresh_interval_seconds
        ):
            return

        source = self.s_config.signal_source
        if source.kind == "csv" and source.path:
            self._load_csv_signals(source.path)
        elif source.kind == "rest" and source.url:
            self._load_rest_signals(source.url)
        elif source.kind == "mock":
            self._signals = {}
        self._last_refresh = now

    def _load_csv_signals(self, path: str) -> None:
        import csv

        signals: Dict[str, Dict[str, float]] = {}
        with open(path, newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                market_id = row.get("market_id")
                direction = row.get("direction", "flat")
                confidence = float(row.get("confidence", "1.0"))
                if not market_id:
                    continue
                signals[market_id] = {"direction": direction, "confidence": confidence}
        self._signals = signals

    def _load_rest_signals(self, url: str) -> None:
        resp = httpx.get(url, timeout=5.0)
        resp.raise_for_status()
        data = resp.json()
        signals: Dict[str, Dict[str, float]] = {}
        for entry in data:
            market_id = entry.get("market_id")
            direction = entry.get("direction", "flat")
            confidence = float(entry.get("confidence", 1.0))
            if not market_id:
                continue
            signals[market_id] = {"direction": direction, "confidence": confidence}
        self._signals = signals

    def on_market_data(
        self,
        market: Market,
        order_book: OrderBook,
        positions: Dict[str, Position],
        now: datetime,
    ) -> None:
        self._maybe_refresh_signals(now)

    def on_fill(self, fill: Dict[str, object]) -> None:  # noqa: D401
        """Fills are handled at portfolio level."""

    def generate_orders(self) -> List[Order]:
        now = datetime.utcnow()
        self._maybe_refresh_signals(now)
        orders: List[Order] = []
        for market_id in self.subscribed_markets:
            signal = self._signals.get(market_id)
            if not signal:
                continue

            direction = signal.get("direction", "flat")
            confidence = float(signal.get("confidence", 1.0))
            size = self.s_config.default_size * max(0.0, min(confidence, 1.0))
            if size <= 0:
                continue

            if direction == "long":
                side = OrderSide.BUY
            elif direction == "short":
                side = OrderSide.SELL
            else:
                continue

            # In a real implementation, look up latest mid/last trade price.
            price = 0.5
            outcome_id = market_id
            orders.append(
                Order(
                    market_id=market_id,
                    outcome_id=outcome_id,
                    side=side,
                    price=price,
                    size=size,
                )
            )
        return orders

