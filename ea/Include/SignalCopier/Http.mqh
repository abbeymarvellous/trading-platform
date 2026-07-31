//+------------------------------------------------------------------+
//| Http.mqh                                                          |
//| Thin wrapper around WebRequest(). Every call here can fail for    |
//| reasons outside our control (backend down, URL not allowlisted,   |
//| DNS/timeout) -- callers must treat failure as "try again next     |
//| timer tick", never as fatal.                                      |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_HTTP_MQH
#define SC_HTTP_MQH

#include "Config.mqh"

// MQL5 error code returned by GetLastError() when the target URL has not
// been added under Tools > Options > Expert Advisors > "Allow WebRequest
// for listed URL". WebRequest() cannot add itself to that list -- this is
// a one-time manual step per terminal install (see README.md).
#define SC_ERR_URL_NOT_ALLOWED 4060

struct SHttpResult
{
   int      status;       // HTTP status code, or -1 on transport-level failure
   string   body;
   bool     urlNotAllowed; // true if the failure is the allowlist issue specifically
   string   errorText;
};

class CHttp
{
public:
   static bool Get(const string url, const string extraHeaders, SHttpResult &out)
   {
      uchar data[];
      uchar result[];
      string resultHeaders;

      ResetLastError();
      int status = WebRequest("GET", url, extraHeaders, SC_HTTP_TIMEOUT_MS, data, result, resultHeaders);
      return Finish(status, result, out);
   }

   static bool PostJson(const string url, const string extraHeaders, const string jsonBody, SHttpResult &out)
   {
      uchar data[];
      StringToCharArray(jsonBody, data, 0, StringLen(jsonBody), CP_UTF8);
      // StringToCharArray null-terminates; trim that trailing zero so the
      // body isn't sent with an extra byte some servers choke on.
      int sz = ArraySize(data);
      if(sz > 0 && data[sz - 1] == 0) ArrayResize(data, sz - 1);

      string headers = "Content-Type: application/json\r\n" + extraHeaders;
      uchar result[];
      string resultHeaders;

      ResetLastError();
      int status = WebRequest("POST", url, headers, SC_HTTP_TIMEOUT_MS, data, result, resultHeaders);
      return Finish(status, result, out);
   }

private:
   static bool Finish(const int status, uchar &result[], SHttpResult &out)
   {
      out.status = status;
      out.urlNotAllowed = false;
      out.errorText = "";
      out.body = "";

      if(status == -1)
      {
         int err = GetLastError();
         out.errorText = "WebRequest failed, error " + IntegerToString(err);
         if(err == SC_ERR_URL_NOT_ALLOWED)
         {
            out.urlNotAllowed = true;
            out.errorText = "URL not in MT5 allowed list (Tools > Options > Expert Advisors)";
         }
         return false;
      }

      out.body = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
      if(status < 200 || status >= 300)
      {
         out.errorText = "HTTP " + IntegerToString(status);
         return false;
      }
      return true;
   }
};

#endif // SC_HTTP_MQH
