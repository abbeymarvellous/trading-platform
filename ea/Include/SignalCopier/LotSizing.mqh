//+------------------------------------------------------------------+
//| LotSizing.mqh                                                     |
//| Fixed-lot / percentage-risk sizing, the account-wide total-risk    |
//| cap, and broker volume-step rounding (always down, never up).      |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_LOTSIZING_MQH
#define SC_LOTSIZING_MQH

struct SLotSizeResult
{
   bool     skip;
   string   skipReason;
   double   lot;
   double   riskAmount; // monetary risk (account currency) for the final lot
};

class CLotSizing
{
private:
   static int DecimalsForStep(const double step)
   {
      double s = step;
      int decimals = 0;
      while(decimals < 8 && MathAbs(s - MathRound(s)) > 0.0000001)
      {
         s *= 10;
         decimals++;
      }
      return decimals;
   }

   // Floors to the nearest volume-step multiple. Never rounds up.
   static double RoundDownToStep(const double volume, const double step)
   {
      if(step <= 0) return volume;
      double units = MathFloor(volume / step + 1e-8);
      double vol = units * step;
      return NormalizeDouble(vol, DecimalsForStep(step));
   }

public:
   // Monetary risk (account currency) of `lot` lots given the entry/SL
   // distance on `brokerSymbol`. SYMBOL_TRADE_TICK_VALUE is already
   // broker-converted into account currency, so no manual FX conversion
   // is needed here.
   static double MoneyRiskForLot(const string brokerSymbol, const double entryPrice,
                                  const double slPrice, const double lot)
   {
      double tickValue = SymbolInfoDouble(brokerSymbol, SYMBOL_TRADE_TICK_VALUE);
      double tickSize = SymbolInfoDouble(brokerSymbol, SYMBOL_TRADE_TICK_SIZE);
      if(tickSize <= 0) return 0.0;

      double priceDistance = MathAbs(entryPrice - slPrice);
      double ticks = priceDistance / tickSize;
      return ticks * tickValue * lot;
   }

   // riskMode: "fixed_lot" -> riskValue is the lot size directly.
   //           "percentage" -> riskValue is a risk percentage of balance.
   // hasMaxTotalRiskPct/maxTotalRiskPct: optional account-wide cap, summed
   // across every position this EA currently has open (currentOpenRiskAmount,
   // from CState::GetOpenRiskAmountSum()). Reduces (never increases) the
   // lot size to fit the remaining allowance; skips entirely if even the
   // broker minimum would breach it.
   static SLotSizeResult Calculate(const string brokerSymbol, const double entryPrice, const double slPrice,
                                   const string riskMode, const double riskValue,
                                   const bool hasMaxTotalRiskPct, const double maxTotalRiskPct,
                                   const double currentOpenRiskAmount)
   {
      SLotSizeResult result;
      result.skip = false;
      result.skipReason = "";
      result.lot = 0.0;
      result.riskAmount = 0.0;

      double volMin = SymbolInfoDouble(brokerSymbol, SYMBOL_VOLUME_MIN);
      double volMax = SymbolInfoDouble(brokerSymbol, SYMBOL_VOLUME_MAX);
      double volStep = SymbolInfoDouble(brokerSymbol, SYMBOL_VOLUME_STEP);
      double balance = AccountInfoDouble(ACCOUNT_BALANCE);

      double rawLot;
      if(riskMode == "fixed_lot")
      {
         rawLot = riskValue;
      }
      else // percentage
      {
         double moneyRiskPerLot = MoneyRiskForLot(brokerSymbol, entryPrice, slPrice, 1.0);
         if(moneyRiskPerLot <= 0)
         {
            result.skip = true;
            result.skipReason = "could not compute tick value/size for " + brokerSymbol;
            return result;
         }
         rawLot = (balance * (riskValue / 100.0)) / moneyRiskPerLot;
      }

      double lot = RoundDownToStep(rawLot, volStep);
      if(lot > volMax) lot = RoundDownToStep(volMax, volStep);

      if(lot < volMin)
      {
         result.skip = true;
         result.skipReason = "calculated lot below broker minimum (" + DoubleToString(volMin, 2) + ")";
         return result;
      }

      double riskAmount = MoneyRiskForLot(brokerSymbol, entryPrice, slPrice, lot);

      if(hasMaxTotalRiskPct && balance > 0)
      {
         double capAmount = balance * (maxTotalRiskPct / 100.0);
         double projected = currentOpenRiskAmount + riskAmount;

         if(projected > capAmount)
         {
            double remaining = capAmount - currentOpenRiskAmount;
            if(remaining <= 0)
            {
               result.skip = true;
               result.skipReason = "skipped: total risk cap reached";
               return result;
            }

            double moneyRiskPerLot = MoneyRiskForLot(brokerSymbol, entryPrice, slPrice, 1.0);
            double reducedLot = RoundDownToStep(remaining / moneyRiskPerLot, volStep);

            if(reducedLot < volMin)
            {
               result.skip = true;
               result.skipReason = "skipped: total risk cap reached";
               return result;
            }

            lot = reducedLot;
            riskAmount = MoneyRiskForLot(brokerSymbol, entryPrice, slPrice, lot);
         }
      }

      result.lot = lot;
      result.riskAmount = riskAmount;
      return result;
   }
};

#endif // SC_LOTSIZING_MQH
