# Example answers of the stock sources

No file here is a recorded answer of a live call with a key: Via had no
key on 2026-12-10. Each file is written by hand to the schema its source
publishes, with values made up for the test. The field names are the
schema's.

| File | Written to | Read |
|---|---|---|
| `digikey-token.json` | Digi-Key's OAuth page, the example token answer (`developer.digikey.com/documentation`) | 2026-12-10 |
| `digikey-keyword.json` | `KeywordResponse` and `Product` of the Product Information v4 Swagger file (`developer.digikey.com/node/2360/oas-download`) | 2026-12-10 |
| `digikey-401.json` | the answer `api.digikey.com` gave a call with no valid client id: `DKProblemDetails` | 2026-12-10 |
| `mouser-partnumber.json` | `SearchResponseRoot` and `MouserPart` of the Search API's Swagger file (`api.mouser.com/api/docs/V1`) | 2026-12-10 |
| `mouser-invalid-key.json` | the answer `api.mouser.com` gave a call with a key that is none: HTTP 200 with `Errors` | 2026-12-10 |
| `nexar-token.json` | Nexar's authorization page (`support.nexar.com`, article 101000471994) | 2026-12-10 |
| `nexar-multimatch.json` | `SupPartMatch`, `SupPart`, `SupPartSeller` and `SupOffer` of the schema at `api.nexar.com/graphql?sdl` | 2026-12-10 |
| `lcsc-keywordsearch.json` | the keyword search of LCSC's API for agents, version 2 (`assets.lcsc.com/lcsc/static/wm-openapi.json`) | 2026-12-10 |

`tests/test_stock.py` reads each. A source's first live call with a key
may show a field these files spell another way: the file then changes to
the recorded answer, with the day.
