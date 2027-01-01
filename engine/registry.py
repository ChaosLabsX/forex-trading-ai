from __future__ import annotations

import importlib

from engine.config import PluginConfig, Settings

# kind -> key -> "module.path:ClassName". Every plugin class takes a single
# `settings: Settings` constructor argument. Entries here may name classes that
# don't exist yet - see PLAN.md for which phase implements which plugin.
PLUGIN_REGISTRY: dict[str, dict[str, str]] = {
    "broker": {
        "mt5": "engine.plugins.brokers.mt5_broker:MT5BrokerAdapter",
    },
    "market_data": {
        "mt5": "engine.plugins.market_data.mt5_market_data:MT5MarketDataProvider",
    },
    "strategy": {
        "ema_trend_v1": "engine.plugins.strategies.ema_trend_v1:EMATrendStrategy",
        "london_breakout_v1": "engine.plugins.strategies.london_breakout_v1:LondonBreakoutStrategy",
        "london_breakout_crosses_v1": "engine.plugins.strategies.london_breakout_crosses_v1:LondonBreakoutCrossesStrategy",
        "london_breakout_wide_v1": "engine.plugins.strategies.london_breakout_wide_v1:LondonBreakoutWideStrategy",
        "range_fade_v1": "engine.plugins.strategies.range_fade_v1:RangeFadeStrategy",
        "range_fade_h4_v1": "engine.plugins.strategies.range_fade_h4_v1:RangeFadeH4Strategy",
        "range_fade_index_v1": "engine.plugins.strategies.range_fade_index_v1:RangeFadeIndexStrategy",
        "range_fade_gold_v1": "engine.plugins.strategies.range_fade_gold_v1:RangeFadeGoldStrategy",
        "gotobi_usdjpy_v1": "engine.plugins.strategies.gotobi_usdjpy_v1:GotobiUSDJPYStrategy",
        "donchian_breakout_v1": "engine.plugins.strategies.donchian_breakout_v1:DonchianBreakoutStrategy",
        "donchian_trending_v1": "engine.plugins.strategies.donchian_trending_v1:DonchianTrendingStrategy",
        "trend_daily_v1": "engine.plugins.strategies.trend_daily_v1:TrendDailyStrategy",
        # Lab candidates, added together 2027-01-01 (plugins.yaml: lab_strategies).
        "day_sweep_fade_v1": "engine.plugins.strategies.day_sweep_fade_v1:DaySweepFadeStrategy",
        "round_number_fade_v1": "engine.plugins.strategies.round_number_fade_v1:RoundNumberFadeStrategy",
        "squeeze_break_v1": "engine.plugins.strategies.squeeze_break_v1:SqueezeBreakStrategy",
        "narrow_day_break_v1": "engine.plugins.strategies.narrow_day_break_v1:NarrowDayBreakStrategy",
        "trend_pullback_v1": "engine.plugins.strategies.trend_pullback_v1:TrendPullbackStrategy",
        "session_momentum_v1": "engine.plugins.strategies.session_momentum_v1:SessionMomentumStrategy",
        "asian_fade_v1": "engine.plugins.strategies.asian_fade_v1:AsianFadeStrategy",
        "weekend_gap_fade_v1": "engine.plugins.strategies.weekend_gap_fade_v1:WeekendGapFadeStrategy",
        "engulfing_turn_v1": "engine.plugins.strategies.engulfing_turn_v1:EngulfingTurnStrategy",
        "big_bar_follow_v1": "engine.plugins.strategies.big_bar_follow_v1:BigBarFollowStrategy",
        "day_run_fade_v1": "engine.plugins.strategies.day_run_fade_v1:DayRunFadeStrategy",
        "cousin_fade_v1": "engine.plugins.strategies.cousin_fade_v1:CousinFadeStrategy",
        "friday_unwind_v1": "engine.plugins.strategies.friday_unwind_v1:FridayUnwindStrategy",
        "range_exhaustion_v1": "engine.plugins.strategies.range_exhaustion_v1:RangeExhaustionStrategy",
        "fair_value_gap_v1": "engine.plugins.strategies.fair_value_gap_v1:FairValueGapStrategy",
    },
    "risk_engine": {
        "default": "engine.plugins.risk.default_risk_engine:DefaultRiskEngine",
    },
    "execution_engine": {
        "default": "engine.plugins.execution.default_execution_engine:DefaultExecutionEngine",
    },
    "news_provider": {
        # named "placeholder", not "null", to avoid clashing with YAML's null keyword
        "placeholder": "engine.plugins.news.null_news_provider:NullNewsProvider",
        "forexfactory": "engine.plugins.news.forexfactory_news_provider:ForexFactoryNewsProvider",
    },
    "notification": {
        "console": "engine.plugins.notifications.console_notifier:ConsoleNotifier",
        "telegram": "engine.plugins.notifications.telegram_notifier:TelegramNotifier",
    },
    "ai_provider": {
        "claude": "engine.plugins.ai.claude_ai_provider:ClaudeAIProvider",
    },
}


def load_plugin(kind: str, key: str, settings: Settings):
    try:
        path = PLUGIN_REGISTRY[kind][key]
    except KeyError as exc:
        raise ValueError(f"No plugin registered for {kind}={key!r}") from exc
    module_path, class_name = path.split(":")
    module = importlib.import_module(module_path)
    plugin_class = getattr(module, class_name)
    return plugin_class(settings)


def lab_strategies(plugin_config: PluginConfig, settings: Settings) -> list[str]:
    """The candidates this process may run: all of them on the demo lab, none
    on a live engine.

    The gate would block them on live anyway (no READY, not enabled). This is
    the lock before that one: a strategy that was never loaded cannot be armed
    by a slip on the dashboard. Both settings are asked because each alone can
    be wrong: a live engine refuses to start with TEST_MODE on (loop.py), so
    TEST_MODE is the one that cannot be true there by accident."""
    if settings.live_trading_enabled or not settings.test_mode:
        return []
    return list(plugin_config.lab_strategies)


class EngineComposition:
    """The wired-up set of subsystems the engine runs with. Built once at
    startup from config; nothing in the engine imports a concrete plugin
    module directly."""

    def __init__(self, plugin_config: PluginConfig, settings: Settings) -> None:
        self.broker = (
            load_plugin("broker", plugin_config.broker, settings) if plugin_config.broker else None
        )
        self.market_data = (
            load_plugin("market_data", plugin_config.market_data, settings)
            if plugin_config.market_data
            else None
        )
        self.strategies = [
            load_plugin("strategy", key, settings)
            for key in (*plugin_config.strategies, *lab_strategies(plugin_config, settings))
        ]
        self.risk_engine = (
            load_plugin("risk_engine", plugin_config.risk_engine, settings)
            if plugin_config.risk_engine
            else None
        )
        self.execution_engine = (
            load_plugin("execution_engine", plugin_config.execution_engine, settings)
            if plugin_config.execution_engine
            else None
        )
        self.news_provider = (
            load_plugin("news_provider", plugin_config.news_provider, settings)
            if plugin_config.news_provider
            else None
        )
        self.notifications = [
            load_plugin("notification", key, settings) for key in plugin_config.notifications
        ]
        self.ai_provider = (
            load_plugin("ai_provider", plugin_config.ai_provider, settings)
            if plugin_config.ai_provider
            else None
        )


def build_engine(
    settings: Settings | None = None,
    plugin_config: PluginConfig | None = None,
) -> EngineComposition:
    settings = settings or Settings()
    plugin_config = plugin_config or PluginConfig.from_yaml()
    return EngineComposition(plugin_config, settings)
