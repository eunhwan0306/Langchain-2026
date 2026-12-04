import yfinance as yf
from duckduckgo_search import DDGS
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("FinanceMarketServer")


@mcp.tool()
def get_stock_quote(ticker: str) -> str:
    """Fetch current stock price, previous close, and market cap for a US stock ticker (e.g., AAPL, MSFT, NVDA)."""
    try:
        stock = yf.Ticker(ticker.upper())
        info = stock.fast_info
        price = getattr(info, "last_price", None)
        prev = getattr(info, "previous_close", None)
        mcap = getattr(info, "market_cap", None)
        if price is None:
            return f"Could not retrieve price data for {ticker}."
        change_pct = ((price - prev) / prev * 100) if prev else 0.0
        return (
            f"Ticker: {ticker.upper()} | Current Price: ${price:.2f} | "
            f"Change: {change_pct:+.2f}% | Market Cap: ${mcap:,.0f}"
        )
    except Exception as e:
        return f"Error fetching stock quote for {ticker}: {str(e)}"


@mcp.tool()
def get_usd_krw_rate() -> str:
    """Fetch the latest USD to KRW exchange rate."""
    try:
        fx = yf.Ticker("KRW=X")
        rate = getattr(fx.fast_info, "last_price", None)
        if rate is None:
            return "Unable to fetch USD/KRW exchange rate."
        return f"Current USD/KRW Exchange Rate: 1 USD = {rate:,.2f} KRW"
    except Exception as e:
        return f"Error fetching exchange rate: {str(e)}"


@mcp.tool()
def search_financial_news(query: str, max_results: int = 3) -> str:
    """Search recent financial news headlines and snippets for a given query."""
    try:
        results = []
        with DDGS() as ddgs:
            for r in ddgs.news(query, max_results=max_results):
                results.append(f"- {r.get('title')} ({r.get('source')}): {r.get('body')}")
        return "\n".join(results) if results else "No recent news found."
    except Exception as e:
        return f"Error searching news: {str(e)}"


if __name__ == "__main__":
    mcp.run(transport="stdio")
