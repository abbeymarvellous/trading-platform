//+------------------------------------------------------------------+
//| SignalCopier.mq5                                                  |
//| Pure execution/risk-sizing layer for subscriber MT5 accounts.      |
//| Polls the Laravel backend for trade signals, executes them per     |
//| the subscriber's own settings, and reports status back. Contains   |
//| no trading/strategy logic of its own -- see the phase brief and    |
//| README.md for the full contract this implements against.          |
//+------------------------------------------------------------------+
#property copyright "SignalCopier"
#property link      ""
#property version   "1.00"
#property strict

#include <Trade/Trade.mqh>
#include <SignalCopier/Config.mqh>
#include <SignalCopier/Json.mqh>
#include <SignalCopier/Http.mqh>
#include <SignalCopier/State.mqh>
#include <SignalCopier/SymbolMap.mqh>
#include <SignalCopier/LotSizing.mqh>
#include <SignalCopier/Backend.mqh>
#include <SignalCopier/Panel.mqh>

input string LicenseKey       = "";
input string AccountToken     = "";
input string BackendBaseUrl   = "https://yourdomain.com/api/ea";
input int    PollIntervalSeconds = 20;
input string SoftwareName     = "PLACEHOLDER_NAME";

CState   g_state;
CBackend g_backend;
CTrade   g_trade;
CPanel   g_panel;

bool     g_lastPollOk = false;
datetime g_lastPollTimeUtc = 0;
string   g_lastPollError = "";
string   g_licenseStatus = "unknown";
bool     g_accountSuspended = false;
bool     g_eaOutdated = false;
string   g_lastSignalSummary = "";
string   g_tickWarnings = "";
bool     g_hasMaxRiskPct = false;
double   g_maxRiskPct = 0;

//+------------------------------------------------------------------+
int OnInit()
{
   if(StringLen(LicenseKey) == 0 || StringLen(AccountToken) == 0)
   {
      Alert("SignalCopier: LicenseKey and AccountToken must be set in the EA inputs.");
      return INIT_PARAMETERS_INCORRECT;
   }

   if(PollIntervalSeconds < 15 || PollIntervalSeconds > 30)
      Print("SignalCopier: PollIntervalSeconds=", PollIntervalSeconds,
            " is outside the agreed 15-30s range -- continuing anyway.");

   string dbName = "SignalCopier_" + IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN)) + ".sqlite";
   if(!g_state.Open(dbName))
   {
      Alert("SignalCopier: could not open/create local state database '", dbName, "'.");
      return INIT_FAILED;
   }

   g_backend.Init(BackendBaseUrl, LicenseKey, AccountToken);
   g_panel.Create(ChartID());

   EventSetTimer(PollIntervalSeconds);
   OnTimer(); // run one cycle immediately so the panel isn't blank until the first timer fire

   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   EventKillTimer();
   g_panel.Destroy();
   g_state.Close();
}

//+------------------------------------------------------------------+
void OnTick()
{
   // All work happens on the poll timer -- OnTick is intentionally empty
   // since this EA does not react to price ticks.
}

//+------------------------------------------------------------------+
void OnTimer()
{
   g_tickWarnings = "";
   RunCycle();
   RenderPanel();
}

//+------------------------------------------------------------------+
void AddWarning(const string text)
{
   if(text == "") return;
   Print("SignalCopier: ", text);
   g_tickWarnings += (g_tickWarnings == "" ? "" : " | ") + text;
}

//+------------------------------------------------------------------+
// ISO8601 -> UTC datetime. The backend always sends UTC (Laravel app
// timezone is UTC), so the offset component (if any) is not parsed --
// only the first 19 characters ("YYYY-MM-DDTHH:MM:SS") are used.
//+------------------------------------------------------------------+
datetime ParseIso8601Utc(const string iso)
{
   if(StringLen(iso) < 19) return 0;
   string datePart = StringSubstr(iso, 0, 10);
   string timePart = StringSubstr(iso, 11, 8);
   StringReplace(datePart, "-", ".");
   return StringToTime(datePart + " " + timePart);
}

//+------------------------------------------------------------------+
void RunCycle()
{
   SBackendCallResult callResult;
   CJsonValue *root = g_backend.FetchPendingSignals(EA_VERSION, callResult);

   if(root == NULL)
   {
      g_lastPollOk = false;
      g_lastPollError = callResult.errorText;
      AddWarning("poll failed: " + callResult.errorText);
      // Local reconciliation and retries are independent of backend
      // reachability -- still run them so open trades keep getting tracked.
      ApplyPendingTpUpdates();
      RetryPendingAcknowledgements();
      SweepExpiredPendingOrders();
      ReconcileFillsAndCloses();
      return;
   }

   g_lastPollOk = true;
   g_lastPollTimeUtc = TimeGMT();
   g_lastPollError = "";

   CJsonValue *licenseVal = root.Get("license_status");
   g_licenseStatus = (licenseVal != NULL) ? licenseVal.AsString("expired") : "expired";

   CJsonValue *suspendedVal = root.Get("account_suspended");
   g_accountSuspended = (suspendedVal != NULL) ? suspendedVal.AsBool(false) : false;

   CJsonValue *outdatedVal = root.Get("ea_outdated");
   g_eaOutdated = (outdatedVal != NULL) ? outdatedVal.AsBool(false) : false;

   CJsonValue *settings = root.Get("settings");
   CJsonValue *signals = root.Get("signals");
   CJsonValue *tpUpdates = root.Get("tp_updates");

   if(settings != NULL && !settings.IsNull() && signals != NULL)
      ProcessNewSignals(signals, settings);

   if(tpUpdates != NULL)
      RegisterTpUpdates(tpUpdates);

   delete root;

   ApplyPendingTpUpdates();
   RetryPendingAcknowledgements();
   SweepExpiredPendingOrders();
   ReconcileFillsAndCloses();
}

//+------------------------------------------------------------------+
void ProcessNewSignals(CJsonValue *signals, CJsonValue *settings)
{
   CJsonValue *riskModeVal = settings.Get("risk_mode");
   string riskMode = (riskModeVal != NULL) ? riskModeVal.AsString("percentage") : "percentage";

   CJsonValue *riskValueVal = settings.Get("risk_value");
   double riskValue = (riskValueVal != NULL) ? riskValueVal.AsDouble(1.0) : 1.0;

   CJsonValue *maxRiskVal = settings.Get("max_total_risk_pct");
   bool hasMaxRisk = (maxRiskVal != NULL) && !maxRiskVal.IsNull();
   double maxRiskPct = hasMaxRisk ? maxRiskVal.AsDouble(0) : 0;
   g_hasMaxRiskPct = hasMaxRisk;
   g_maxRiskPct = maxRiskPct;

   int n = signals.Size();
   for(int i = 0; i < n; i++)
   {
      CJsonValue *sig = signals.At(i);
      if(sig == NULL) continue;

      CJsonValue *idVal = sig.Get("signal_id");
      long signalId = (idVal != NULL) ? idVal.AsLong(0) : 0;
      if(signalId == 0) continue;

      // Dedup: the backend never redelivers, but this also protects
      // against acting twice on the same response within one process.
      if(g_state.IsSignalKnown(signalId)) continue;

      string pair = sig.Get("pair") != NULL ? sig.Get("pair").AsString("") : "";
      string direction = sig.Get("direction") != NULL ? sig.Get("direction").AsString("") : "";
      double entry = sig.Get("entry_price") != NULL ? sig.Get("entry_price").AsDouble(0) : 0;
      double sl = sig.Get("sl_price") != NULL ? sig.Get("sl_price").AsDouble(0) : 0;
      double tp = sig.Get("tp_price") != NULL ? sig.Get("tp_price").AsDouble(0) : 0;
      string entryType = sig.Get("entry_type") != NULL ? sig.Get("entry_type").AsString("") : "";
      string expiryStr = sig.Get("expiry_time") != NULL ? sig.Get("expiry_time").AsString("") : "";
      datetime expiryUtc = ParseIso8601Utc(expiryStr);

      bool hasExtTp = false;
      double extTp = 0;
      CJsonValue *metadata = sig.Get("reasoning_metadata");
      if(metadata != NULL)
      {
         CJsonValue *extTpVal = metadata.FindRecursive("suggested_extended_tp");
         if(extTpVal != NULL && !extTpVal.IsNull())
         {
            hasExtTp = true;
            extTp = extTpVal.AsDouble(0);
         }
      }

      // Persist the instant it's received -- crash-safety line. If the
      // terminal dies between here and acknowledge, this signal is not
      // lost, since the backend will never redeliver it.
      g_state.InsertReceived(signalId, pair, direction, entry, sl, tp, entryType, expiryUtc, hasExtTp, extTp);

      g_lastSignalSummary = pair + " " + direction + " @ " + DoubleToString(entry, 5) +
                            " (exp " + TimeToString(expiryUtc, TIME_DATE | TIME_MINUTES) + " UTC)";

      PlaceSignal(signalId, pair, direction, entry, sl, expiryUtc, hasMaxRisk, maxRiskPct, riskMode, riskValue);
   }
}

//+------------------------------------------------------------------+
void PlaceSignal(const long signalId, const string pair, const string direction,
                  const double entry, const double sl, const datetime expiryUtc,
                  const bool hasMaxRisk, const double maxRiskPct, const string riskMode, const double riskValue)
{
   string warning;
   string brokerSymbol = CSymbolMap::Resolve(pair, warning);
   if(brokerSymbol == "")
   {
      g_state.MarkSkipped(signalId, warning);
      AddWarning(warning);
      return;
   }
   g_state.SetBrokerSymbol(signalId, brokerSymbol);

   // Netting-mode conflict: an opposite-direction position on the same
   // symbol would net against (reduce/flip) an existing one instead of
   // opening cleanly, on brokers that don't support independent hedged
   // positions. Same-direction stacking (e.g. a SCOB add-on) is left
   // alone -- the broker just merges it into the existing net position.
   ENUM_ACCOUNT_MARGIN_MODE marginMode = (ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   if(marginMode != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
   {
      string existingDirection;
      if(g_state.HasActiveOnSymbol(brokerSymbol, existingDirection) && existingDirection != direction)
      {
         string reason = "skipped: netting-mode conflict on " + brokerSymbol;
         g_state.MarkSkipped(signalId, reason);
         AddWarning(reason);
         return;
      }
   }

   STradeRow row;
   if(!g_state.LoadBySignalId(signalId, row)) return;

   double currentRisk = g_state.GetOpenRiskAmountSum();
   SLotSizeResult sizing = CLotSizing::Calculate(brokerSymbol, entry, sl, riskMode, riskValue,
                                                  hasMaxRisk, maxRiskPct, currentRisk);
   if(sizing.skip)
   {
      g_state.MarkSkipped(signalId, sizing.skipReason);
      AddWarning(sizing.skipReason);
      return;
   }

   PlaceOrderWithRetries(signalId, brokerSymbol, direction, entry, sl, row.tpPrice, expiryUtc,
                         sizing.lot, sizing.riskAmount);
}

//+------------------------------------------------------------------+
void PlaceOrderWithRetries(const long signalId, const string brokerSymbol, const string direction,
                           const double entry, const double sl, const double tp, const datetime expiryUtc,
                           const double lot, const double riskAmount)
{
   ENUM_ORDER_TYPE orderType = (direction == "buy") ? ORDER_TYPE_BUY_LIMIT : ORDER_TYPE_SELL_LIMIT;

   // Order expiration is broker-server-time, but expiryUtc is UTC --
   // shift by the current server/UTC offset.
   long serverOffset = (long)TimeTradeServer() - (long)TimeGMT();
   datetime expirationServer = expiryUtc + serverOffset;

   string comment = SoftwareName;
   if(StringLen(comment) > 31) comment = StringSubstr(comment, 0, 31); // MT5 trade comments commonly truncate at 31 chars

   bool success = false;
   for(int attempt = 1; attempt <= SC_ORDER_MAX_RETRIES && !success; attempt++)
   {
      success = g_trade.OrderOpen(brokerSymbol, orderType, lot, 0.0, entry, sl, tp,
                                   ORDER_TIME_SPECIFIED, expirationServer, comment);
      if(!success)
      {
         Print("SignalCopier: order placement failed for signal ", signalId, " attempt ", attempt,
               " retcode=", g_trade.ResultRetcode(), " (", g_trade.ResultRetcodeDescription(), ")");
         if(attempt < SC_ORDER_MAX_RETRIES) Sleep(SC_ORDER_RETRY_DELAY_MS);
      }
   }

   if(!success)
   {
      string reason = "placement failed after " + IntegerToString(SC_ORDER_MAX_RETRIES) +
                      " attempts: " + g_trade.ResultRetcodeDescription();
      g_state.MarkFailed(signalId, reason);
      AddWarning("FAILED to place " + brokerSymbol + " " + direction + ": " + reason);

      STradeRow failedRow;
      if(g_state.LoadBySignalId(signalId, failedRow)) DoAcknowledge(failedRow);
      return;
   }

   ulong orderTicket = g_trade.ResultOrder();
   g_state.MarkPlacedPending(signalId, orderTicket, lot, riskAmount);

   STradeRow row;
   if(g_state.LoadBySignalId(signalId, row)) DoAcknowledge(row);
}

//+------------------------------------------------------------------+
// Handles both the success path (order placed, reporting ticket/lot/open
// price) and the failure path (status="failed", so the backend still gets
// a trade_log record for admin visibility even though nothing was placed).
// Used both right after placement and by RetryPendingAcknowledgements.
//+------------------------------------------------------------------+
void DoAcknowledge(const STradeRow &row)
{
   long tradeLogId = 0;
   SBackendCallResult result;
   bool ok;

   if(row.state == SC_STATE_FAILED)
   {
      ok = g_backend.AcknowledgeFailure(row.signalId, tradeLogId, result);
   }
   else
   {
      string ticketId = IntegerToString((long)row.orderTicket);
      ok = g_backend.AcknowledgeSignal(row.signalId, ticketId, row.lotSize, row.entryPrice,
                                       row.hasSuggestedExtendedTp, row.suggestedExtendedTp, tradeLogId, result);
   }

   if(!ok)
   {
      AddWarning("acknowledge failed for signal " + IntegerToString(row.signalId) + " (will retry): " + result.errorText);
      return; // stays with trade_log_id=0, retried via RetryPendingAcknowledgements
   }

   g_state.MarkAcknowledged(row.signalId, tradeLogId);
}

//+------------------------------------------------------------------+
void RetryPendingAcknowledgements()
{
   STradeRow rows[];
   g_state.LoadPendingAcknowledge(rows);
   for(int i = 0; i < ArraySize(rows); i++)
      DoAcknowledge(rows[i]);
}

//+------------------------------------------------------------------+
void RegisterTpUpdates(CJsonValue *tpUpdates)
{
   int n = tpUpdates.Size();
   for(int i = 0; i < n; i++)
   {
      CJsonValue *item = tpUpdates.At(i);
      if(item == NULL) continue;

      CJsonValue *idVal = item.Get("trade_log_id");
      CJsonValue *tpVal = item.Get("confirmed_tp");
      long tradeLogId = (idVal != NULL) ? idVal.AsLong(0) : 0;
      double confirmedTp = (tpVal != NULL) ? tpVal.AsDouble(0) : 0;
      if(tradeLogId == 0) continue;

      g_state.SetTpUpdatePending(tradeLogId, confirmedTp);
   }
}

//+------------------------------------------------------------------+
void ApplyPendingTpUpdates()
{
   STradeRow rows[];
   g_state.LoadTpUpdatePending(rows);

   for(int i = 0; i < ArraySize(rows); i++)
   {
      STradeRow row = rows[i];
      bool applied = false;

      if(row.state == SC_STATE_PLACED_PENDING && row.orderTicket != 0)
      {
         if(OrderSelect(row.orderTicket))
         {
            applied = g_trade.OrderModify(row.orderTicket, row.entryPrice, row.slPrice, row.confirmedTp,
                                          (ENUM_ORDER_TYPE_TIME)OrderGetInteger(ORDER_TYPE_TIME),
                                          (datetime)OrderGetInteger(ORDER_TIME_EXPIRATION));
         }
      }
      else if(row.state == SC_STATE_OPEN && row.positionTicket != 0)
      {
         if(PositionSelectByTicket(row.positionTicket))
            applied = g_trade.PositionModify(row.positionTicket, row.slPrice, row.confirmedTp);
      }

      if(!applied)
      {
         AddWarning("TP update modify failed for ticket " +
                    IntegerToString((long)(row.orderTicket != 0 ? row.orderTicket : row.positionTicket)));
         continue;
      }

      // Only clear tp_update_pending once the backend has confirmed --
      // OrderModify/PositionModify are idempotent for the same target
      // values, so retrying the modify on a later tick if only the confirm
      // call failed is harmless.
      bool confirmed = false;
      if(row.tradeLogId != 0)
      {
         SBackendCallResult result;
         confirmed = g_backend.ConfirmTpUpdate(row.tradeLogId, result);
         if(!confirmed)
            AddWarning("tp-updated confirm failed for trade_log " + IntegerToString(row.tradeLogId) + " (will retry)");
      }
      if(confirmed) g_state.ClearTpUpdatePending(row.id);
   }
}

//+------------------------------------------------------------------+
void SweepExpiredPendingOrders()
{
   STradeRow rows[];
   g_state.LoadByState(SC_STATE_PLACED_PENDING, rows);
   datetime nowUtc = TimeGMT();

   for(int i = 0; i < ArraySize(rows); i++)
   {
      STradeRow row = rows[i];
      if(nowUtc < row.expiryTimeUtc) continue;
      if(row.orderTicket == 0) continue;
      if(!OrderSelect(row.orderTicket)) continue; // already gone -- ReconcileFillsAndCloses handles it

      if(!g_trade.OrderDelete(row.orderTicket))
      {
         AddWarning("failed to cancel expired pending order " + IntegerToString((long)row.orderTicket));
         continue;
      }

      g_state.MarkCancelled(row.id);
      if(row.tradeLogId != 0)
      {
         SBackendCallResult result;
         if(!g_backend.ReportTradeStatus(row.tradeLogId, "cancelled", false, 0, result))
            AddWarning("status=cancelled report failed for trade_log " + IntegerToString(row.tradeLogId));
      }
   }
}

//+------------------------------------------------------------------+
// Finds the position opened by a given (now historical) order ticket by
// scanning the cached deal history for that order's entry ("IN") deal.
//+------------------------------------------------------------------+
ulong FindPositionForOrder(const ulong orderTicket)
{
   int total = HistoryDealsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong dealTicket = HistoryDealGetTicket(i);
      if(dealTicket == 0) continue;
      if((ulong)HistoryDealGetInteger(dealTicket, DEAL_ORDER) == orderTicket &&
         (long)HistoryDealGetInteger(dealTicket, DEAL_ENTRY) == DEAL_ENTRY_IN)
         return (ulong)HistoryDealGetInteger(dealTicket, DEAL_POSITION_ID);
   }
   return 0;
}

//+------------------------------------------------------------------+
void ReconcilePendingToFilled()
{
   STradeRow rows[];
   g_state.LoadByState(SC_STATE_PLACED_PENDING, rows);

   for(int i = 0; i < ArraySize(rows); i++)
   {
      STradeRow row = rows[i];
      if(row.orderTicket == 0) continue;
      if(OrderSelect(row.orderTicket)) continue; // still live and pending

      if(!HistoryOrderSelect(row.orderTicket)) continue; // timing gap -- retry next tick

      long state = HistoryOrderGetInteger(row.orderTicket, ORDER_STATE);

      if(state == ORDER_STATE_FILLED)
      {
         ulong positionTicket = FindPositionForOrder(row.orderTicket);
         if(positionTicket == 0) continue; // opening deal not cached yet -- retry next tick

         g_state.MarkOpen(row.id, positionTicket);
         if(row.tradeLogId != 0)
         {
            SBackendCallResult result;
            if(!g_backend.ReportTradeStatus(row.tradeLogId, "filled", false, 0, result))
               AddWarning("status=filled report failed for trade_log " + IntegerToString(row.tradeLogId));
         }
      }
      else // ORDER_STATE_CANCELED / ORDER_STATE_EXPIRED / ORDER_STATE_REJECTED
      {
         g_state.MarkCancelled(row.id);
         if(row.tradeLogId != 0)
         {
            SBackendCallResult result;
            if(!g_backend.ReportTradeStatus(row.tradeLogId, "cancelled", false, 0, result))
               AddWarning("status=cancelled report failed for trade_log " + IntegerToString(row.tradeLogId));
         }
      }
   }
}

//+------------------------------------------------------------------+
void ReconcileOpenToClosed()
{
   STradeRow rows[];
   g_state.LoadByState(SC_STATE_OPEN, rows);

   for(int i = 0; i < ArraySize(rows); i++)
   {
      STradeRow row = rows[i];
      if(row.positionTicket == 0) continue;
      if(PositionSelectByTicket(row.positionTicket)) continue; // still open

      double closePrice = 0;
      string closedState = SC_STATE_CLOSED_MANUALLY;
      bool found = false;

      int total = HistoryDealsTotal();
      for(int d = total - 1; d >= 0; d--) // walk backwards -- closing deal is the most recent
      {
         ulong dealTicket = HistoryDealGetTicket(d);
         if(dealTicket == 0) continue;
         if((ulong)HistoryDealGetInteger(dealTicket, DEAL_POSITION_ID) != row.positionTicket) continue;

         long entry = HistoryDealGetInteger(dealTicket, DEAL_ENTRY);
         // DEAL_ENTRY_OUT is a normal close; DEAL_ENTRY_OUT_BY is a hedge-mode
         // "close by" an opposite position -- both end the position.
         if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY) continue;

         closePrice = HistoryDealGetDouble(dealTicket, DEAL_PRICE);
         long reason = HistoryDealGetInteger(dealTicket, DEAL_REASON);

         // DEAL_REASON_SL/DEAL_REASON_TP are exact -- MT5 only sets them when
         // the close was actually triggered by that order. Every other
         // reason (DEAL_REASON_CLIENT/MOBILE/WEB/EXPERT, DEAL_REASON_SO,
         // ROLLOVER, VMARGIN, SPLIT, CORPORATE_ACTION) means something other
         // than our own SL/TP closed it -- since this EA never modifies or
         // closes trades itself, that's always "not us": a manual close,
         // a stop-out, or a broker-side corporate action.
         if(reason == DEAL_REASON_SL) closedState = SC_STATE_CLOSED_SL;
         else if(reason == DEAL_REASON_TP) closedState = SC_STATE_CLOSED_TP;
         else closedState = SC_STATE_CLOSED_MANUALLY;

         found = true;
         break;
      }

      if(!found) continue; // closing deal not cached yet -- retry next tick

      g_state.MarkClosed(row.id, closedState);
      if(row.tradeLogId != 0)
      {
         SBackendCallResult result;
         string status = closedState; // SC_STATE_CLOSED_* values match the backend's status strings exactly
         if(!g_backend.ReportTradeStatus(row.tradeLogId, status, true, closePrice, result))
            AddWarning("status=" + status + " report failed for trade_log " + IntegerToString(row.tradeLogId));
      }
   }
}

//+------------------------------------------------------------------+
void ReconcileFillsAndCloses()
{
   HistorySelect(TimeCurrent() - 30 * 86400, TimeCurrent() + 3600);
   ReconcilePendingToFilled();
   ReconcileOpenToClosed();
}

//+------------------------------------------------------------------+
void RenderPanel()
{
   SPanelData d;
   d.connected = g_lastPollOk;
   d.lastPollTimeUtc = g_lastPollTimeUtc;
   d.pollError = g_lastPollError;
   d.licenseStatus = g_licenseStatus;
   d.accountSuspended = g_accountSuspended;
   d.eaOutdated = g_eaOutdated;
   d.openPositions = g_state.GetOpenPositionCount();

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double riskAmount = g_state.GetOpenRiskAmountSum();
   d.currentRiskPct = (balance > 0) ? (riskAmount / balance * 100.0) : 0.0;
   d.hasRiskCap = g_hasMaxRiskPct;
   d.riskCapPct = g_maxRiskPct;

   d.lastSignalSummary = g_lastSignalSummary;
   d.warnings = g_tickWarnings;

   g_panel.Update(d);
}
