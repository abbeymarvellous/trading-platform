//+------------------------------------------------------------------+
//| State.mqh                                                         |
//| Local, crash-safe trade ledger backed by MQL5's built-in SQLite   |
//| support. This exists because the backend hands out each signal    |
//| exactly once (delivered_at is stamped the instant it's returned,  |
//| there is no redelivery) -- so the EA itself is the only record of |
//| "received but not yet placed/acknowledged" work, and that record  |
//| must survive a terminal crash or restart between receipt and      |
//| acknowledgement.                                                  |
//|                                                                    |
//| It also doubles as the definitive list of "positions/orders this  |
//| EA placed" (by exact ticket, not comment/magic-number guessing)   |
//| for the risk-cap sum and the on-chart panel's position count.     |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_STATE_MQH
#define SC_STATE_MQH

#include "Config.mqh"

// Lifecycle states, see Config.mqh SC_STATE_* constants.
struct STradeRow
{
   long     id;
   long     signalId;
   long     tradeLogId;      // 0 until backend acknowledge succeeds
   string   pair;
   string   brokerSymbol;
   string   direction;
   double   entryPrice;
   double   slPrice;
   double   tpPrice;
   string   entryType;
   datetime expiryTimeUtc;
   double   lotSize;
   double   riskAmount;      // monetary risk in account currency at placement time
   ulong    orderTicket;     // pending order ticket
   ulong    positionTicket;  // filled position ticket (0 until filled)
   double   confirmedTp;
   bool     tpUpdatePending;
   string   state;
   string   failReason;
   bool     hasSuggestedExtendedTp;
   double   suggestedExtendedTp;
};

class CState
{
private:
   int      m_db;
   bool     m_ok;

   string   Escape(const string s)
   {
      string out = s;
      StringReplace(out, "'", "''");
      return out;
   }

   string   Q(const string s) { return "'" + Escape(s) + "'"; }

   bool     Exec(const string sql)
   {
      if(!DatabaseExecute(m_db, sql))
      {
         Print("SignalCopier: DB exec failed (", GetLastError(), "): ", sql);
         return false;
      }
      return true;
   }

   void     FillRow(int request, STradeRow &row)
   {
      long tmp;
      DatabaseColumnLong(request, 0, row.id);
      DatabaseColumnLong(request, 1, row.signalId);
      DatabaseColumnLong(request, 2, row.tradeLogId);
      DatabaseColumnText(request, 3, row.pair);
      DatabaseColumnText(request, 4, row.brokerSymbol);
      DatabaseColumnText(request, 5, row.direction);
      DatabaseColumnDouble(request, 6, row.entryPrice);
      DatabaseColumnDouble(request, 7, row.slPrice);
      DatabaseColumnDouble(request, 8, row.tpPrice);
      DatabaseColumnText(request, 9, row.entryType);
      DatabaseColumnLong(request, 10, tmp); row.expiryTimeUtc = (datetime)tmp;
      DatabaseColumnDouble(request, 11, row.lotSize);
      DatabaseColumnDouble(request, 12, row.riskAmount);
      DatabaseColumnLong(request, 13, tmp); row.orderTicket = (ulong)tmp;
      DatabaseColumnLong(request, 14, tmp); row.positionTicket = (ulong)tmp;
      DatabaseColumnDouble(request, 15, row.confirmedTp);
      long tpPendingInt;
      DatabaseColumnLong(request, 16, tpPendingInt); row.tpUpdatePending = (tpPendingInt != 0);
      DatabaseColumnText(request, 17, row.state);
      DatabaseColumnText(request, 18, row.failReason);
      long hasTpInt;
      DatabaseColumnLong(request, 19, hasTpInt); row.hasSuggestedExtendedTp = (hasTpInt != 0);
      DatabaseColumnDouble(request, 20, row.suggestedExtendedTp);
   }

   static string Cols()
   {
      return "id,signal_id,trade_log_id,pair,broker_symbol,direction,entry_price,sl_price,tp_price,"
             "entry_type,expiry_time,lot_size,risk_amount,order_ticket,position_ticket,"
             "confirmed_tp,tp_update_pending,state,fail_reason,suggested_extended_tp_set,suggested_extended_tp";
   }

public:
            CState() { m_db = INVALID_HANDLE; m_ok = false; }
           ~CState() { Close(); }

   bool     Open(const string dbFileName)
   {
      m_db = DatabaseOpen(dbFileName, DATABASE_OPEN_READWRITE | DATABASE_OPEN_CREATE);
      if(m_db == INVALID_HANDLE)
      {
         Print("SignalCopier: failed to open local database '", dbFileName, "', error ", GetLastError());
         m_ok = false;
         return false;
      }

      m_ok = Exec(
         "CREATE TABLE IF NOT EXISTS trades ("
         "id INTEGER PRIMARY KEY AUTOINCREMENT,"
         "signal_id INTEGER UNIQUE NOT NULL,"
         "trade_log_id INTEGER NOT NULL DEFAULT 0,"
         "pair TEXT NOT NULL,"
         "broker_symbol TEXT NOT NULL DEFAULT '',"
         "direction TEXT NOT NULL,"
         "entry_price REAL NOT NULL,"
         "sl_price REAL NOT NULL,"
         "tp_price REAL NOT NULL,"
         "entry_type TEXT NOT NULL,"
         "expiry_time INTEGER NOT NULL,"
         "lot_size REAL NOT NULL DEFAULT 0,"
         "risk_amount REAL NOT NULL DEFAULT 0,"
         "order_ticket INTEGER NOT NULL DEFAULT 0,"
         "position_ticket INTEGER NOT NULL DEFAULT 0,"
         "confirmed_tp REAL NOT NULL DEFAULT 0,"
         "tp_update_pending INTEGER NOT NULL DEFAULT 0,"
         "state TEXT NOT NULL,"
         "fail_reason TEXT NOT NULL DEFAULT '',"
         "suggested_extended_tp_set INTEGER NOT NULL DEFAULT 0,"
         "suggested_extended_tp REAL NOT NULL DEFAULT 0,"
         "created_at INTEGER NOT NULL,"
         "updated_at INTEGER NOT NULL"
         ")"
      );
      if(m_ok) Exec("CREATE INDEX IF NOT EXISTS idx_trades_state ON trades(state)");
      return m_ok;
   }

   void     Close()
   {
      if(m_db != INVALID_HANDLE) { DatabaseClose(m_db); m_db = INVALID_HANDLE; }
   }

   bool     IsOk() const { return m_ok; }

   bool     IsSignalKnown(const long signalId)
   {
      int request = DatabasePrepare(m_db, "SELECT id FROM trades WHERE signal_id=?1");
      if(request == INVALID_HANDLE) return false;
      DatabaseBind(request, 0, signalId);
      bool found = DatabaseRead(request);
      DatabaseFinalize(request);
      return found;
   }

   // Persist the instant a signal is received, before any order-placement
   // attempt -- this is the crash-safety line in the sand.
   bool     InsertReceived(const long signalId, const string pair, const string direction,
                            const double entry, const double sl, const double tp,
                            const string entryType, const datetime expiryUtc,
                            const bool hasSuggestedExtendedTp, const double suggestedExtendedTp)
   {
      datetime now = TimeGMT();
      string sql = StringFormat(
         "INSERT OR IGNORE INTO trades (signal_id,pair,broker_symbol,direction,entry_price,sl_price,tp_price,"
         "entry_type,expiry_time,state,suggested_extended_tp_set,suggested_extended_tp,created_at,updated_at) "
         "VALUES (%I64d,%s,'',%s,%s,%s,%s,%s,%I64d,%s,%d,%s,%I64d,%I64d)",
         signalId, Q(pair), Q(direction),
         DoubleToString(entry, 8), DoubleToString(sl, 8), DoubleToString(tp, 8),
         Q(entryType), (long)expiryUtc, Q(SC_STATE_RECEIVED),
         hasSuggestedExtendedTp ? 1 : 0, DoubleToString(suggestedExtendedTp, 8),
         (long)now, (long)now
      );
      return Exec(sql);
   }

   bool     SetBrokerSymbol(const long signalId, const string brokerSymbol)
   {
      return Exec(StringFormat("UPDATE trades SET broker_symbol=%s, updated_at=%I64d WHERE signal_id=%I64d",
                                Q(brokerSymbol), (long)TimeGMT(), signalId));
   }

   bool     MarkSkipped(const long signalId, const string reason)
   {
      return Exec(StringFormat("UPDATE trades SET state=%s, fail_reason=%s, updated_at=%I64d WHERE signal_id=%I64d",
                                Q(SC_STATE_SKIPPED), Q(reason), (long)TimeGMT(), signalId));
   }

   bool     MarkFailed(const long signalId, const string reason)
   {
      return Exec(StringFormat("UPDATE trades SET state=%s, fail_reason=%s, updated_at=%I64d WHERE signal_id=%I64d",
                                Q(SC_STATE_FAILED), Q(reason), (long)TimeGMT(), signalId));
   }

   bool     MarkPlacedPending(const long signalId, const ulong orderTicket, const double lotSize, const double riskAmount)
   {
      return Exec(StringFormat(
         "UPDATE trades SET state=%s, order_ticket=%I64u, lot_size=%s, risk_amount=%s, updated_at=%I64d WHERE signal_id=%I64d",
         Q(SC_STATE_PLACED_PENDING), orderTicket, DoubleToString(lotSize, 2), DoubleToString(riskAmount, 2),
         (long)TimeGMT(), signalId));
   }

   bool     MarkAcknowledged(const long signalId, const long tradeLogId)
   {
      return Exec(StringFormat("UPDATE trades SET trade_log_id=%I64d, updated_at=%I64d WHERE signal_id=%I64d",
                                tradeLogId, (long)TimeGMT(), signalId));
   }

   bool     MarkOpen(const long id, const ulong positionTicket)
   {
      return Exec(StringFormat("UPDATE trades SET state=%s, position_ticket=%I64u, updated_at=%I64d WHERE id=%I64d",
                                Q(SC_STATE_OPEN), positionTicket, (long)TimeGMT(), id));
   }

   bool     MarkCancelled(const long id)
   {
      return Exec(StringFormat("UPDATE trades SET state=%s, updated_at=%I64d WHERE id=%I64d",
                                Q(SC_STATE_CANCELLED), (long)TimeGMT(), id));
   }

   bool     MarkClosed(const long id, const string closedState)
   {
      return Exec(StringFormat("UPDATE trades SET state=%s, updated_at=%I64d WHERE id=%I64d",
                                Q(closedState), (long)TimeGMT(), id));
   }

   bool     SetTpUpdatePending(const long tradeLogId, const double confirmedTp)
   {
      return Exec(StringFormat(
         "UPDATE trades SET tp_update_pending=1, confirmed_tp=%s, updated_at=%I64d WHERE trade_log_id=%I64d",
         DoubleToString(confirmedTp, 8), (long)TimeGMT(), tradeLogId));
   }

   bool     ClearTpUpdatePending(const long id)
   {
      return Exec(StringFormat("UPDATE trades SET tp_update_pending=0, updated_at=%I64d WHERE id=%I64d",
                                (long)TimeGMT(), id));
   }

   bool     LoadByState(const string state, STradeRow &rows[])
   {
      ArrayResize(rows, 0);
      int request = DatabasePrepare(m_db, "SELECT " + Cols() + " FROM trades WHERE state=?1");
      if(request == INVALID_HANDLE) return false;
      DatabaseBind(request, 0, state);
      while(DatabaseRead(request))
      {
         int n = ArraySize(rows);
         ArrayResize(rows, n + 1);
         FillRow(request, rows[n]);
      }
      DatabaseFinalize(request);
      return true;
   }

   bool     LoadByTradeLogId(const long tradeLogId, STradeRow &row)
   {
      int request = DatabasePrepare(m_db, "SELECT " + Cols() + " FROM trades WHERE trade_log_id=?1");
      if(request == INVALID_HANDLE) return false;
      DatabaseBind(request, 0, tradeLogId);
      bool found = DatabaseRead(request);
      if(found) FillRow(request, row);
      DatabaseFinalize(request);
      return found;
   }

   bool     LoadBySignalId(const long signalId, STradeRow &row)
   {
      int request = DatabasePrepare(m_db, "SELECT " + Cols() + " FROM trades WHERE signal_id=?1");
      if(request == INVALID_HANDLE) return false;
      DatabaseBind(request, 0, signalId);
      bool found = DatabaseRead(request);
      if(found) FillRow(request, row);
      DatabaseFinalize(request);
      return found;
   }

   // Rows still needing an acknowledge call: either an order was placed
   // locally (we have a ticket) but the backend never confirmed receipt of
   // it, or placement failed outright and the failure-acknowledge hasn't
   // gone through yet. trade_log_id is unset in both cases. Covers the
   // "ack failed" retry path across timer ticks / restarts.
   bool     LoadPendingAcknowledge(STradeRow &rows[])
   {
      ArrayResize(rows, 0);
      int request = DatabasePrepare(m_db,
         "SELECT " + Cols() + " FROM trades WHERE trade_log_id=0 AND state IN (?1,?2,?3)");
      if(request == INVALID_HANDLE) return false;
      DatabaseBind(request, 0, SC_STATE_PLACED_PENDING);
      DatabaseBind(request, 1, SC_STATE_OPEN);
      DatabaseBind(request, 2, SC_STATE_FAILED);
      while(DatabaseRead(request))
      {
         int n = ArraySize(rows);
         ArrayResize(rows, n + 1);
         FillRow(request, rows[n]);
      }
      DatabaseFinalize(request);
      return true;
   }

   bool     LoadTpUpdatePending(STradeRow &rows[])
   {
      ArrayResize(rows, 0);
      int request = DatabasePrepare(m_db, "SELECT " + Cols() + " FROM trades WHERE tp_update_pending=1");
      if(request == INVALID_HANDLE) return false;
      while(DatabaseRead(request))
      {
         int n = ArraySize(rows);
         ArrayResize(rows, n + 1);
         FillRow(request, rows[n]);
      }
      DatabaseFinalize(request);
      return true;
   }

   double   GetOpenRiskAmountSum()
   {
      int request = DatabasePrepare(m_db, "SELECT COALESCE(SUM(risk_amount),0) FROM trades WHERE state=?1");
      if(request == INVALID_HANDLE) return 0.0;
      DatabaseBind(request, 0, SC_STATE_OPEN);
      double sum = 0.0;
      if(DatabaseRead(request)) DatabaseColumnDouble(request, 0, sum);
      DatabaseFinalize(request);
      return sum;
   }

   int      GetOpenPositionCount()
   {
      int request = DatabasePrepare(m_db, "SELECT COUNT(*) FROM trades WHERE state=?1");
      if(request == INVALID_HANDLE) return 0;
      DatabaseBind(request, 0, SC_STATE_OPEN);
      long count = 0;
      if(DatabaseRead(request)) DatabaseColumnLong(request, 0, count);
      DatabaseFinalize(request);
      return (int)count;
   }

   // Does an open/pending position already exist on this broker symbol
   // (used for the netting-mode conflict check).
   bool     HasActiveOnSymbol(const string brokerSymbol, string &existingDirection)
   {
      int request = DatabasePrepare(m_db,
         "SELECT direction FROM trades WHERE broker_symbol=?1 AND state IN (?2,?3) LIMIT 1");
      if(request == INVALID_HANDLE) return false;
      DatabaseBind(request, 0, brokerSymbol);
      DatabaseBind(request, 1, SC_STATE_PLACED_PENDING);
      DatabaseBind(request, 2, SC_STATE_OPEN);
      bool found = DatabaseRead(request);
      if(found) DatabaseColumnText(request, 0, existingDirection);
      DatabaseFinalize(request);
      return found;
   }
};

#endif // SC_STATE_MQH
