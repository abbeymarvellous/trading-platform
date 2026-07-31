//+------------------------------------------------------------------+
//| SymbolMap.mqh                                                     |
//| Resolves a signal's canonical pair name (e.g. "EURUSD") to this   |
//| broker's actual tradable symbol. Anchors on an exact match against |
//| a finite list of known suffix/prefix noise patterns rather than   |
//| blind stripping, to avoid false-matching genuinely different       |
//| instruments that happen to share a prefix (e.g. a "USDT"-quoted    |
//| crypto symbol vs a plain USD one).                                 |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_SYMBOLMAP_MQH
#define SC_SYMBOLMAP_MQH

#include "Config.mqh"

class CSymbolMap
{
private:
   static bool EqualsIgnoreCase(const string a, const string b)
   {
      string ua = a, ub = b;
      StringToUpper(ua);
      StringToUpper(ub);
      return ua == ub;
   }

   static bool EndsWithIgnoreCase(const string s, const string suffix)
   {
      int sl = StringLen(s), fl = StringLen(suffix);
      if(fl == 0 || fl > sl) return false;
      return EqualsIgnoreCase(StringSubstr(s, sl - fl, fl), suffix);
   }

   static bool StartsWithIgnoreCase(const string s, const string prefix)
   {
      int sl = StringLen(s), pl = StringLen(prefix);
      if(pl == 0 || pl > sl) return false;
      return EqualsIgnoreCase(StringSubstr(s, 0, pl), prefix);
   }

   // Strips at most one known prefix and one known suffix. Won't strip a
   // suffix if doing so would leave fewer than 3 characters -- guards
   // against degenerate matches on very short broker symbol names.
   static string StripAffixes(const string raw)
   {
      string s = raw;

      for(int i = 0; i < ArraySize(SC_SYMBOL_PREFIXES); i++)
      {
         if(StartsWithIgnoreCase(s, SC_SYMBOL_PREFIXES[i]))
         {
            s = StringSubstr(s, StringLen(SC_SYMBOL_PREFIXES[i]));
            break;
         }
      }

      for(int i = 0; i < ArraySize(SC_SYMBOL_SUFFIXES); i++)
      {
         string suf = SC_SYMBOL_SUFFIXES[i];
         if(EndsWithIgnoreCase(s, suf) && (StringLen(s) - StringLen(suf)) >= 3)
         {
            s = StringSubstr(s, 0, StringLen(s) - StringLen(suf));
            break;
         }
      }

      return s;
   }

public:
   // Returns the resolved broker symbol, or "" if zero/multiple matches
   // (warning is filled in either failure case for the on-chart panel).
   static string Resolve(const string canonicalPair, string &warning)
   {
      warning = "";
      string matches[];
      int total = SymbolsTotal(false);

      for(int i = 0; i < total; i++)
      {
         string sym = SymbolName(i, false);
         if(sym == "") continue;

         bool isMatch = EqualsIgnoreCase(sym, canonicalPair) ||
                        EqualsIgnoreCase(StripAffixes(sym), canonicalPair);

         if(isMatch)
         {
            int n = ArraySize(matches);
            ArrayResize(matches, n + 1);
            matches[n] = sym;
         }
      }

      if(ArraySize(matches) == 1) return matches[0];

      if(ArraySize(matches) == 0)
      {
         warning = "unmapped symbol: " + canonicalPair;
         return "";
      }

      string joined = "";
      for(int i = 0; i < ArraySize(matches); i++)
         joined += (i > 0 ? ", " : "") + matches[i];
      warning = "ambiguous symbol: " + canonicalPair + " -> [" + joined + "]";
      return "";
   }
};

#endif // SC_SYMBOLMAP_MQH
