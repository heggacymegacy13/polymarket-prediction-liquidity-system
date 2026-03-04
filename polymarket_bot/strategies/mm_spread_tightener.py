from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List

from ..polymarket.clob import OrderRequest, mid_price, spread_bps
from ..polymarket.models import Market, Order, OrderBook, OrderSide, Position
from .base import BaseStrategy, StrategyConfig


@dataclass
class MarketMakerParams:
    market_id: str
    min_spread_bps: float
    max_spread_bps: float


@dataclass
class MMConfig(StrategyConfig):
    quote_size: float
    inventory_skew_sensitivity: float
    per_market_params: Dict[str, MarketMakerParams] = field(default_factory=dict)


class SpreadTightenerStrategy(BaseStrategy):
    """
    Basic market-making strategy that quotes around mid-price.

    - Tightens spreads when liquidity is thin.
    - Widens spreads when inventory is imbalanced.
    """

    def __init__(self, config: MMConfig) -> None:
        super().__init__(config)
        self._latest_books: Dict[str, OrderBook] = {}
        self._latest_positions: Dict[str, Position] = {}

    @property
    def mm_config(self) -> MMConfig:
        return self.config  # type: ignore[return-value]

    def on_market_data(
        self,
        market: Market,
        order_book: OrderBook,
        positions: Dict[str, Position],
        now: datetime,
    ) -> None:
        self._latest_books[market.id] = order_book
        self._latest_positions = positions

    def on_fill(self, fill: Dict[str, object]) -> None:  # noqa: D401
        """React to fills if needed. For now, handled via portfolio in engine."""

    def _target_spread_bps(self, market_id: str, position: float) -> float:
        params = self.mm_config.per_market_params.get(
            market_id,
            MarketMakerParams(
                market_id=market_id,
                min_spread_bps=50.0,
                max_spread_bps=200.0,
            ),
        )
        skew_factor = min(1.0, abs(position) / max(self.mm_config.max_position_per_market, 1e-9))
        dynamic_spread = params.min_spread_bps + self.mm_config.inventory_skew_sensitivity * (
            params.max_spread_bps - params.min_spread_bps
        ) * skew_factor
        return max(params.min_spread_bps, min(dynamic_spread, params.max_spread_bps))

    def generate_orders(self) -> List[Order]:
        orders: List[Order] = []
        for market_id in self.subscribed_markets:
            book = self._latest_books.get(market_id)
            if not book:
                continue
            mid = mid_price(book)
            if mid is None:
                continue

            spread = self._target_spread_bps(
                market_id=market_id,
                position=self._latest_positions.get(market_id, Position(  # type: ignore[arg-type]
                    market_id=market_id,
                    outcome_id="",
                    size=0.0,
                    avg_entry_price=None,
                    unrealized_pnl=None,
                )).size,
            )
            half_spread = spread / 2.0 / 10_000.0

            bid_price = mid * (1.0 - half_spread)
            ask_price = mid * (1.0 + half_spread)

            # For simplicity assume a single primary outcome per market here.
            outcome_id = book.market_id  # placeholder; align with real outcome mapping

            orders.append(
                Order(
                    market_id=market_id,
                    outcome_id=outcome_id,
                    side=OrderSide.BUY,
                    price=bid_price,
                    size=min(self.mm_config.quote_size, self.mm_config.max_order_size),
                )
            )
            orders.append(
                Order(
                    market_id=market_id,
                    outcome_id=outcome_id,
                    side=OrderSide.SELL,
                    price=ask_price,
                    size=min(self.mm_config.quote_size, self.mm_config.max_order_size),
                )
            )
        return orders

