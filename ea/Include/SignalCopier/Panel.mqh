//+------------------------------------------------------------------+
//| Panel.mqh                                                         |
//| Lightweight on-chart status panel built from plain chart objects  |
//| (OBJ_RECTANGLE_LABEL background + OBJ_LABEL text lines) -- avoids  |
//| the overhead of CCanvas for what is just a handful of text rows,  |
//| redrawn once per timer tick rather than per-tick.                 |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_PANEL_MQH
#define SC_PANEL_MQH

#define SC_PANEL_PREFIX "SC_PANEL_"
#define SC_PANEL_WIDTH  340
#define SC_PANEL_LINE_H 16
#define SC_PANEL_LINES  8

struct SPanelData
{
   bool     connected;
   datetime lastPollTimeUtc;
   string   pollError;
   string   licenseStatus;
   bool     accountSuspended;
   bool     eaOutdated;
   int      openPositions;
   bool     hasRiskCap;
   double   riskCapPct;
   double   currentRiskPct;
   string   lastSignalSummary;
   string   warnings; // "\n"-joined unmapped-symbol / skip warnings from the latest tick
};

class CPanel
{
private:
   long     m_chartId;

   string   Name(const string suffix) { return SC_PANEL_PREFIX + suffix; }

   void     SetLabel(const string suffix, const int line, const string text, const color clr)
   {
      string name = Name(suffix);
      if(ObjectFind(m_chartId, name) < 0)
      {
         ObjectCreate(m_chartId, name, OBJ_LABEL, 0, 0, 0);
         ObjectSetInteger(m_chartId, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
         ObjectSetInteger(m_chartId, name, OBJPROP_XDISTANCE, 12);
         ObjectSetString(m_chartId, name, OBJPROP_FONT, "Consolas");
         ObjectSetInteger(m_chartId, name, OBJPROP_FONTSIZE, 8);
         ObjectSetInteger(m_chartId, name, OBJPROP_SELECTABLE, false);
         ObjectSetInteger(m_chartId, name, OBJPROP_HIDDEN, true);
      }
      ObjectSetInteger(m_chartId, name, OBJPROP_YDISTANCE, 10 + line * SC_PANEL_LINE_H);
      ObjectSetString(m_chartId, name, OBJPROP_TEXT, text);
      ObjectSetInteger(m_chartId, name, OBJPROP_COLOR, clr);
   }

public:
   void     Create(const long chartId)
   {
      m_chartId = chartId;
      string bg = Name("BG");
      ObjectCreate(m_chartId, bg, OBJ_RECTANGLE_LABEL, 0, 0, 0);
      ObjectSetInteger(m_chartId, bg, OBJPROP_CORNER, CORNER_LEFT_UPPER);
      ObjectSetInteger(m_chartId, bg, OBJPROP_XDISTANCE, 6);
      ObjectSetInteger(m_chartId, bg, OBJPROP_YDISTANCE, 6);
      ObjectSetInteger(m_chartId, bg, OBJPROP_XSIZE, SC_PANEL_WIDTH);
      ObjectSetInteger(m_chartId, bg, OBJPROP_YSIZE, (SC_PANEL_LINES + 2) * SC_PANEL_LINE_H);
      ObjectSetInteger(m_chartId, bg, OBJPROP_BGCOLOR, C'20,20,20');
      ObjectSetInteger(m_chartId, bg, OBJPROP_BORDER_TYPE, BORDER_FLAT);
      ObjectSetInteger(m_chartId, bg, OBJPROP_COLOR, clrDimGray);
      ObjectSetInteger(m_chartId, bg, OBJPROP_BACK, false);
      ObjectSetInteger(m_chartId, bg, OBJPROP_SELECTABLE, false);
      ObjectSetInteger(m_chartId, bg, OBJPROP_HIDDEN, true);
   }

   void     Destroy()
   {
      ObjectsDeleteAll(m_chartId, SC_PANEL_PREFIX);
   }

   void     Update(const SPanelData &d)
   {
      int line = 0;

      if(d.connected)
         SetLabel("CONN", line++, "Backend: connected (last poll " + TimeToString(d.lastPollTimeUtc, TIME_DATE | TIME_MINUTES | TIME_SECONDS) + " UTC)", clrLimeGreen);
      else
         SetLabel("CONN", line++, "Backend: UNREACHABLE - " + d.pollError, clrOrangeRed);

      color licenseClr = clrLimeGreen;
      string licenseLine = "License: " + d.licenseStatus;
      if(d.licenseStatus == "expired") { licenseClr = clrOrangeRed; licenseLine += " -- no new trades will be opened"; }
      else if(d.licenseStatus == "trial") licenseClr = clrKhaki;
      SetLabel("LICENSE", line++, licenseLine, licenseClr);

      if(d.accountSuspended)
         SetLabel("SUSPENDED", line++, "Account: SUSPENDED (no new trades)", clrOrangeRed);
      else
         SetLabel("SUSPENDED", line++, "Account: active", clrLimeGreen);

      SetLabel("POSITIONS", line++, "Open positions (this EA): " + IntegerToString(d.openPositions), clrWhite);

      string riskLine;
      if(d.hasRiskCap)
         riskLine = StringFormat("Risk: %.2f%% / %.2f%% cap", d.currentRiskPct, d.riskCapPct);
      else
         riskLine = StringFormat("Risk: %.2f%% (no cap set)", d.currentRiskPct);
      SetLabel("RISK", line++, riskLine, d.hasRiskCap && d.currentRiskPct >= d.riskCapPct ? clrOrangeRed : clrWhite);

      SetLabel("LASTSIGNAL", line++, "Last signal: " + (d.lastSignalSummary == "" ? "(none yet)" : d.lastSignalSummary), clrSilver);

      if(d.eaOutdated)
         SetLabel("OUTDATED", line++, "EA update available -- please update", clrKhaki);
      else
         SetLabel("OUTDATED", line++, "", clrSilver);

      SetLabel("WARNINGS", line++, d.warnings == "" ? "" : "Warnings: " + d.warnings, clrOrange);

      ChartRedraw(m_chartId);
   }
};

#endif // SC_PANEL_MQH
