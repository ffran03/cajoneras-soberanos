"""Módulo financiero puro (sin I/O): días, calendario, flujos, rendimientos y cajonera."""
from .analytics import MarketContext, Valuation, adjust_price, evaluate, fit_log_curve, quote_for_primary
from .calendar_ar import BusinessCalendar
from .indices import FxProjection, IndexSeries
from .instruments import Instrument, instrument_from_dict
from .orderbook import Fill, Level, OrderBook, walk_book
from .yields import YieldError, xirr

__all__ = [
    "BusinessCalendar", "Fill", "FxProjection", "IndexSeries", "Instrument", "Level", "MarketContext",
    "OrderBook", "Valuation", "YieldError", "adjust_price", "evaluate", "fit_log_curve",
    "instrument_from_dict", "quote_for_primary", "walk_book", "xirr",
]
