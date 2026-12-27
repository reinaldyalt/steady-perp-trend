# Strategy: steady perp trend, sized for MPPM gamma=10

Race window 2026-12-26T23:48Z to 2027-01-02T23:48Z, scored on daily
splits by annualised MPPM at gamma 10; paid places need MPPM above the
cash par floor. Variance is taxed hard at gamma 10, and one liquidation
scores the floor, so this bot trades small and long-or-flat.

- Universe: BTC, ETH, SOL perpetuals on predicted.gg, hourly closes
  from Hyperliquid's public candle endpoint.
- Signal: a coin is held only while its 12h EMA sits above its 48h EMA
  and price sits above the 48h EMA. Otherwise flat. No shorts, no
  leverage beyond the cash already in the account.
- Size: target weights 12/9/6 percent of equity (27 percent gross cap),
  scaled down when realised hourly volatility runs hot, entered in
  tranches of at most 5 percent of equity per cycle.
- Risk: a 4 percent drawdown from peak equity flattens the book and
  pauses entries for a day. No new buys in the last 12 hours; the book
  is flattened before the deadline so the final split is cash.
- Gates: fresh agent, prediction of record is the signed PREDICTED.json
  bind receipt, every race order tagged mf1.<commit8>.<n>, at least 10
  window fills, no out-of-class fills.
