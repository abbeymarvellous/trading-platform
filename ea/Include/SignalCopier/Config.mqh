//+------------------------------------------------------------------+
//| Config.mqh                                                       |
//| Shared constants and small enums used across the EA.             |
//| Bump EA_VERSION manually per release -- the backend compares it   |
//| against ea_versions.version_number to flag outdated clients.      |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_CONFIG_MQH
#define SC_CONFIG_MQH

#define EA_VERSION "1.1.0"

#define SC_HTTP_TIMEOUT_MS   8000
#define SC_ORDER_MAX_RETRIES 3
#define SC_ORDER_RETRY_DELAY_MS 2000

// Local trade-ledger lifecycle states (State.mqh, column `state`).
#define SC_STATE_RECEIVED       "received"       // signal persisted, not yet placed
#define SC_STATE_PLACED_PENDING "placed_pending"  // pending limit order live at broker
#define SC_STATE_OPEN            "open"            // pending order filled -> position open
#define SC_STATE_CLOSED_TP       "closed_tp"
#define SC_STATE_CLOSED_SL       "closed_sl"
#define SC_STATE_CLOSED_MANUALLY "closed_manually" // closed by a deal reason other than SL/TP
#define SC_STATE_CANCELLED       "cancelled"       // expired unfilled, or backend-cancelled
#define SC_STATE_FAILED          "failed"          // OrderSend failed after retries
#define SC_STATE_SKIPPED         "skipped"         // never attempted (unmapped symbol, risk cap, netting conflict)

// Known broker symbol suffix/prefix noise stripped during symbol mapping.
// Kept as a plain string list rather than regex -- MQL5 has no native regex
// and this covers the overwhelming majority of broker naming schemes.
const string SC_SYMBOL_SUFFIXES[] = {
   ".a", ".b", ".c", ".raw", ".ecn", ".pro", ".m", ".micro",
   "-ecn", "-raw", "-pro", "_ecn", "_raw",
   "m", "c", "z", "i", "pro", "ecn", "raw"
};
const string SC_SYMBOL_PREFIXES[] = {
   "#", "*", "micro", "mini"
};

#endif // SC_CONFIG_MQH
