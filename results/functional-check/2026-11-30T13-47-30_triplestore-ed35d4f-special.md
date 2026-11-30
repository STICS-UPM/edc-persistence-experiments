# Functional check: triplestore-ed35d4f-special

0 passed, 3 failed, 2 skipped (2026-11-30T13:47:30+00:00).

| Check | Part | What | Exposes | Result | Detail |
|---|---|---|---|---|---|
| AS-1 | catalogue | assets: create | - | FAIL | HTTP 500: <html> <head> <meta http-equiv="Content-Type" content="text/html;charset=ISO-8859-1"/> <title>Error 500 Internal Server Error</title> </head> <body> <h2>HTTP ERROR 500 Internal Server Error</h2> <tabl |
| CD-1 | catalogue | contractdefinitions: create | - | FAIL | HTTP 500: <html> <head> <meta http-equiv="Content-Type" content="text/html;charset=ISO-8859-1"/> <title>Error 500 Internal Server Error</title> </head> <body> <h2>HTTP ERROR 500 Internal Server Error</h2> <tabl |
| PD-1 | catalogue | policydefinitions: create | - | FAIL | HTTP 500: <html> <head> <meta http-equiv="Content-Type" content="text/html;charset=ISO-8859-1"/> <title>Error 500 Internal Server Error</title> </head> <body> <h2>HTTP ERROR 500 Internal Server Error</h2> <tabl |
| PD-10 | catalogue | policy used by a contract definition | EDC rule | SKIP | could not create the contract definition: HTTP 500: <html> <head> <meta http-equiv="Content-Type" content="text/html;charset=ISO-8859-1"/> <title>Error 500 Internal Server Error</title> </head> <body> <h2>HTTP ERROR 500 Internal Server Error</h2> <tabl |
| X | exchange | negotiation, agreement and transfer checks | FN-6..FN-13 | SKIP | no provider given (--provider-mgmt, --provider-dsp) |
