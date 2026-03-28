# Insider Trading Detection

## What is an Insider trade?

A likely insider would be someone that created a new wallet, suddenly dropped huge amounts of money on 2-3 (or 1) related markets close to those markets ending, and the market was manipulatable (a single or very few people can influence the outcome of the event).

- entry timing
- traded very few markets
- minimum size
- time between wallet creation and first trade
- trade concentration

## Objective

The objective of this assignment is to build a system that can classify insider trades on Polymarket historically and in real time.

## Expectations

1. System architecture
2. Code
  a. Indexing historical and live trades from Polymarket via the OrderFilled event
   b. Indexing first USDC.e deposit transaction for wallets on Polymarket
   c. Storing trades (and other required information) on some database that can be used for the insider detection algorithm
   d. Algorithm to detect insider trades and optimal parameters and weights for each factor in the model

## Timeline

Before end of day 19th January. Purposely kept short to test work quality under time pressure.

## References

### Polymarket

1. [https://github.com/Polymarket/polymarket-subgraph](https://github.com/Polymarket/polymarket-subgraph)
2. Sample order filled transaction: [https://polygonscan.com/tx/0x6599fcc58912b6ea1f3fbed5a801b28399097edfac3216fbf3cbbc9763837273](https://polygonscan.com/tx/0x6599fcc58912b6ea1f3fbed5a801b28399097edfac3216fbf3cbbc9763837273)
3. OrderFilled event emission from Polymarket smart contract: [https://github.com/Polymarket/cf-exchange/blob/main/src/exchange/mixins/Trading.sol#L108](https://github.com/Polymarket/cf-exchange/blob/main/src/exchange/mixins/Trading.sol#L108)

### USDC.e transfers

1. USDC.e on Polygon Smart Contract: [https://polygonscan.com/address/0x2791bca1f2de4661ed88a30c99a7a9449aa84174](https://polygonscan.com/address/0x2791bca1f2de4661ed88a30c99a7a9449aa84174)
2. Transfer event emission from ERC20 token smart contract: [https://github.com/OpenZeppelin/openzeppelin-contracts/blob/master/contracts/token/ERC20/ERC20.sol#L203](https://github.com/OpenZeppelin/openzeppelin-contracts/blob/master/contracts/token/ERC20/ERC20.sol#L203)

### Some previous insider trades

# Major insider wallets:

# Google d4vd market alpha raccoon

# 0xee50a31c3f5a7c77824b12a941a54388a2827ed6

# [https://x.com/drizzl3r/status/1996434092749914596?s=20](https://x.com/drizzl3r/status/1996434092749914596?s=20)

# 3rd most streamed Spotify artist hogriddahhhh

# 0xc51eedc01790252d571648cb4abd8e9876de5202 (not insider just smart guy scraped)

# [https://x.com/PolymarketStory/status/1995933029349634389?s=20](https://x.com/PolymarketStory/status/1995933029349634389?s=20)

# Maduro out SBet365

# 0x6baf05d193692bb208d616709e27442c910a94c5

# [https://x.com/thejayden/status/2010844183301374290?s=20](https://x.com/thejayden/status/2010844183301374290?s=20)

# Maduro out unnamed wallet

# 0x31a56e9e690c621ed21de08cb559e9524cdb8ed9

# [https://x.com/Andrey_10gwei/status/2007904168791454011?s=20](https://x.com/Andrey_10gwei/status/2007904168791454011?s=20)

# Israel iran ricosuave wallet

# 0x0afc7ce56285bde1fbe3a75efaffdfc86d6530b2

# [https://x.com/AdameMedia/status/2009011970780037534?s=20](https://x.com/AdameMedia/status/2009011970780037534?s=20)

# Trump pardon cz gj1

# 0x7f1329ade2ec162c6f8791dad99125e0dc49801c

# [https://x.com/Polysights/status/1977716009797570865?s=20](https://x.com/Polysights/status/1977716009797570865?s=20)

# Micro strategy fromagi

# 0x976685b6e867a0400085b1273309e84cd0fc627c

# [https://x.com/Polysights/status/1997753083934204049?s=20](https://x.com/Polysights/status/1997753083934204049?s=20)

# draftkings flaccidwillie

# 0x55ea982cebff271722419595e0659ef297b48d7c

# [https://x.com/Polysights/status/1999361742405611964?s=20](https://x.com/Polysights/status/1999361742405611964?s=20)

