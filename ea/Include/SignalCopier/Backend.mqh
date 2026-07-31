//+------------------------------------------------------------------+
//| Backend.mqh                                                       |
//| Typed wrappers over each /api/ea/* endpoint. license_key and       |
//| account_token travel as query params on the GET and as JSON body   |
//| fields on the POSTs (that's what Laravel's $request->input() reads |
//| for each verb) -- not headers. X-EA-Version is a header, since the |
//| backend reads it via $request->header() with a query fallback.    |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_BACKEND_MQH
#define SC_BACKEND_MQH

#include "Config.mqh"
#include "Http.mqh"
#include "Json.mqh"

struct SBackendCallResult
{
   bool     ok;
   bool     urlNotAllowed;
   string   errorText;
   int      httpStatus;
};

class CBackend
{
private:
   string   m_baseUrl;
   string   m_licenseKey;
   string   m_accountToken;

   static string UrlEncode(const string s)
   {
      string result = "";
      int len = StringLen(s);
      for(int i = 0; i < len; i++)
      {
         ushort c = StringGetCharacter(s, i);
         bool unreserved = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                           (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~';
         if(unreserved) result += ShortToString(c);
         else result += StringFormat("%%%02X", c);
      }
      return result;
   }

   void     FromHttp(const SHttpResult &http, SBackendCallResult &out)
   {
      out.ok = false;
      out.urlNotAllowed = http.urlNotAllowed;
      out.errorText = http.errorText;
      out.httpStatus = http.status;
   }

public:
   void     Init(const string baseUrl, const string licenseKey, const string accountToken)
   {
      m_baseUrl = baseUrl;
      if(StringLen(m_baseUrl) > 0 && StringGetCharacter(m_baseUrl, StringLen(m_baseUrl) - 1) == '/')
         m_baseUrl = StringSubstr(m_baseUrl, 0, StringLen(m_baseUrl) - 1);
      m_licenseKey = licenseKey;
      m_accountToken = accountToken;
   }

   string   AuthQueryString() const
   {
      return "license_key=" + UrlEncode(m_licenseKey) + "&account_token=" + UrlEncode(m_accountToken);
   }

   // Caller owns the returned CJsonValue tree (NULL on failure) and must
   // delete it once done reading.
   CJsonValue *FetchPendingSignals(const string eaVersion, SBackendCallResult &out)
   {
      string url = m_baseUrl + "/pending-signals?" + AuthQueryString();
      string headers = "X-EA-Version: " + eaVersion + "\r\n";

      SHttpResult http;
      if(!CHttp::Get(url, headers, http))
      {
         FromHttp(http, out);
         return NULL;
      }

      CJsonParser parser;
      CJsonValue *root = parser.Parse(http.body);
      if(root == NULL)
      {
         out.ok = false;
         out.urlNotAllowed = false;
         out.errorText = "malformed JSON in pending-signals response";
         out.httpStatus = http.status;
         return NULL;
      }

      out.ok = true;
      out.urlNotAllowed = false;
      out.errorText = "";
      out.httpStatus = http.status;
      return root;
   }

   // Shared by AcknowledgeSignal/AcknowledgeFailure -- posts the given body
   // to /signals/{signalId}/acknowledge and extracts trade_log_id.
   bool     PostAcknowledge(const long signalId, const string jsonBody, long &outTradeLogId, SBackendCallResult &out)
   {
      string url = m_baseUrl + "/signals/" + IntegerToString(signalId) + "/acknowledge";

      SHttpResult http;
      if(!CHttp::PostJson(url, "", jsonBody, http))
      {
         FromHttp(http, out);
         return false;
      }

      CJsonParser parser;
      CJsonValue *root = parser.Parse(http.body);
      outTradeLogId = 0;
      if(root != NULL)
      {
         CJsonValue *idVal = root.Get("trade_log_id");
         if(idVal != NULL) outTradeLogId = idVal.AsLong(0);
         delete root;
      }

      out.ok = true;
      out.urlNotAllowed = false;
      out.errorText = "";
      out.httpStatus = http.status;
      return true;
   }

   // Returns the backend-assigned trade_log_id via outTradeLogId on success.
   bool     AcknowledgeSignal(const long signalId, const string ticketId, const double lotSize,
                               const double openPrice, const bool hasSuggestedExtendedTp,
                               const double suggestedExtendedTp, long &outTradeLogId, SBackendCallResult &out)
   {
      CJsonWriter w;
      w.AddString("license_key", m_licenseKey);
      w.AddString("account_token", m_accountToken);
      w.AddString("ticket_id", ticketId);
      w.AddNumber("lot_size", lotSize);
      w.AddNumber("open_price", openPrice);
      w.AddNullableNumber("suggested_extended_tp", hasSuggestedExtendedTp, suggestedExtendedTp);

      return PostAcknowledge(signalId, w.ToString(), outTradeLogId, out);
   }

   // status="failed" -- ticket_id/lot_size/open_price are optional on the
   // backend in this case (AcknowledgeSignalRequest::rules() uses
   // Rule::requiredIf(!$isFailed)), so they're sent as null. The backend
   // still creates a trade_log row (status=failed) for admin visibility,
   // and returns its id the same way a successful acknowledge does.
   bool     AcknowledgeFailure(const long signalId, long &outTradeLogId, SBackendCallResult &out)
   {
      CJsonWriter w;
      w.AddString("license_key", m_licenseKey);
      w.AddString("account_token", m_accountToken);
      w.AddString("status", "failed");
      w.AddNull("ticket_id");
      w.AddNull("lot_size");
      w.AddNull("open_price");
      w.AddNull("suggested_extended_tp");

      return PostAcknowledge(signalId, w.ToString(), outTradeLogId, out);
   }

   bool     ReportTradeStatus(const long tradeLogId, const string status,
                               const bool hasClosePrice, const double closePrice, SBackendCallResult &out)
   {
      string url = m_baseUrl + "/trades/" + IntegerToString(tradeLogId) + "/status";

      CJsonWriter w;
      w.AddString("license_key", m_licenseKey);
      w.AddString("account_token", m_accountToken);
      w.AddString("status", status);
      w.AddNullableNumber("close_price", hasClosePrice, closePrice);

      SHttpResult http;
      bool sent = CHttp::PostJson(url, "", w.ToString(), http);
      FromHttp(http, out);
      out.ok = sent;
      return sent;
   }

   bool     ConfirmTpUpdate(const long tradeLogId, SBackendCallResult &out)
   {
      string url = m_baseUrl + "/trades/" + IntegerToString(tradeLogId) + "/tp-updated";

      CJsonWriter w;
      w.AddString("license_key", m_licenseKey);
      w.AddString("account_token", m_accountToken);

      SHttpResult http;
      bool sent = CHttp::PostJson(url, "", w.ToString(), http);
      FromHttp(http, out);
      out.ok = sent;
      return sent;
   }
};

#endif // SC_BACKEND_MQH
