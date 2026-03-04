from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, List

from ..polymarket.models import Market, Order, OrderBook, Position


@dataclass
class StrategyConfig:
    """Common configuration fields shared by all strategies."""

    name: str
    markets: List[str]
    max_position_per_market: float
    max_order_size: float


class BaseStrategy(ABC):
    """
    Abstract base class for all strategies.

    Strategies implement a simple lifecycle:
    - on_market_data: update internal state on new snapshots.
    - on_fill: react to executions.
    - generate_orders: propose orders based on current state.
    """

    def __init__(self, config: StrategyConfig) -> None:
        self.config = config

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def subscribed_markets(self) -> Iterable[str]:
        """Return market ids this strategy is interested in."""

        return self.config.markets

    @abstractmethod
    def on_market_data(
        self,
        market: Market,
        order_book: OrderBook,
        positions: Dict[str, Position],
        now: datetime,
    ) -> None:
        """Handle new market data."""

    @abstractmethod
    def on_fill(self, fill: Dict[str, Any]) -> None:
        """Handle fill events."""

    @abstractmethod
    def generate_orders(self) -> List[Order]:
        """
        Generate a list of desired orders.

        The engine and risk manager will further filter and submit these orders.
        """

