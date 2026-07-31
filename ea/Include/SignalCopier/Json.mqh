//+------------------------------------------------------------------+
//| Json.mqh                                                          |
//| Minimal JSON parser (tree) + flat-object writer. MQL5 has no      |
//| built-in JSON support, and the backend responses (pending-signals |
//| in particular) are nested enough that a hand-rolled recursive-    |
//| descent parser is worth it rather than string-scraping.           |
//+------------------------------------------------------------------+
#property strict

#ifndef SC_JSON_MQH
#define SC_JSON_MQH

enum ENUM_JSON_TYPE
{
   JSON_NULL,
   JSON_BOOL,
   JSON_NUMBER,
   JSON_STRING,
   JSON_ARRAY,
   JSON_OBJECT
};

class CJsonValue
{
public:
   ENUM_JSON_TYPE    m_type;
   bool              m_bool;
   double            m_number;
   string            m_string;
   string            m_keys[];
   CJsonValue       *m_values[]; // object member values, parallel to m_keys
   CJsonValue       *m_items[];  // array elements

                     CJsonValue() { m_type = JSON_NULL; m_bool = false; m_number = 0; m_string = ""; }
                    ~CJsonValue() { Clear(); }

   void              Clear()
   {
      for(int i = 0; i < ArraySize(m_values); i++)
         if(CheckPointer(m_values[i]) == POINTER_DYNAMIC)
            delete m_values[i];
      for(int i = 0; i < ArraySize(m_items); i++)
         if(CheckPointer(m_items[i]) == POINTER_DYNAMIC)
            delete m_items[i];
      ArrayResize(m_keys, 0);
      ArrayResize(m_values, 0);
      ArrayResize(m_items, 0);
   }

   bool              IsNull()   const { return m_type == JSON_NULL; }
   bool              IsObject() const { return m_type == JSON_OBJECT; }
   bool              IsArray()  const { return m_type == JSON_ARRAY; }

   int               Size() const
   {
      if(m_type == JSON_OBJECT) return ArraySize(m_keys);
      if(m_type == JSON_ARRAY)  return ArraySize(m_items);
      return 0;
   }

   // Object member lookup. Returns NULL if missing or not an object.
   CJsonValue       *Get(const string key) const
   {
      if(m_type != JSON_OBJECT) return NULL;
      for(int i = 0; i < ArraySize(m_keys); i++)
         if(m_keys[i] == key) return m_values[i];
      return NULL;
   }

   CJsonValue       *At(const int index) const
   {
      if(m_type != JSON_ARRAY) return NULL;
      if(index < 0 || index >= ArraySize(m_items)) return NULL;
      return m_items[index];
   }

   string            AsString(const string def = "") const
   {
      if(m_type == JSON_STRING) return m_string;
      if(m_type == JSON_NUMBER) return DoubleToString(m_number, 8);
      if(m_type == JSON_BOOL)   return m_bool ? "true" : "false";
      return def;
   }

   double            AsDouble(const double def = 0.0) const
   {
      if(m_type == JSON_NUMBER) return m_number;
      if(m_type == JSON_STRING) return StringToDouble(m_string);
      return def;
   }

   long              AsLong(const long def = 0) const
   {
      if(m_type == JSON_NUMBER) return (long)MathRound(m_number);
      if(m_type == JSON_STRING) return StringToInteger(m_string);
      return def;
   }

   bool              AsBool(const bool def = false) const
   {
      if(m_type == JSON_BOOL) return m_bool;
      return def;
   }

   // Depth-first search for the first object member with this key,
   // anywhere in the tree. Used to dig `suggested_extended_tp` out of an
   // arbitrarily-shaped reasoning_metadata blob.
   CJsonValue       *FindRecursive(const string key) const
   {
      if(m_type == JSON_OBJECT)
      {
         for(int i = 0; i < ArraySize(m_keys); i++)
         {
            if(m_keys[i] == key) return m_values[i];
         }
         for(int i = 0; i < ArraySize(m_keys); i++)
         {
            CJsonValue *found = m_values[i].FindRecursive(key);
            if(found != NULL) return found;
         }
      }
      else if(m_type == JSON_ARRAY)
      {
         for(int i = 0; i < ArraySize(m_items); i++)
         {
            CJsonValue *found = m_items[i].FindRecursive(key);
            if(found != NULL) return found;
         }
      }
      return NULL;
   }
};

class CJsonParser
{
private:
   string            m_text;
   int               m_len;
   int               m_pos;
   bool              m_error;

   void              SkipWhitespace()
   {
      while(m_pos < m_len)
      {
         ushort c = StringGetCharacter(m_text, m_pos);
         if(c == ' ' || c == '\t' || c == '\n' || c == '\r') m_pos++;
         else break;
      }
   }

   ushort            Peek()
   {
      if(m_pos >= m_len) return 0;
      return StringGetCharacter(m_text, m_pos);
   }

   bool              Consume(ushort expected)
   {
      if(Peek() != expected) { m_error = true; return false; }
      m_pos++;
      return true;
   }

   bool              MatchLiteral(const string literal)
   {
      int llen = StringLen(literal);
      if(m_pos + llen > m_len) return false;
      for(int i = 0; i < llen; i++)
         if(StringGetCharacter(m_text, m_pos + i) != StringGetCharacter(literal, i)) return false;
      m_pos += llen;
      return true;
   }

   CJsonValue       *ParseValue()
   {
      SkipWhitespace();
      ushort c = Peek();
      if(c == '{') return ParseObject();
      if(c == '[') return ParseArray();
      if(c == '"') return ParseString();
      if(c == 't' || c == 'f') return ParseBoolLiteral();
      if(c == 'n') return ParseNullLiteral();
      if(c == '-' || (c >= '0' && c <= '9')) return ParseNumber();
      m_error = true;
      return NULL;
   }

   CJsonValue       *ParseObject()
   {
      CJsonValue *obj = new CJsonValue();
      obj.m_type = JSON_OBJECT;
      Consume('{');
      SkipWhitespace();
      if(Peek() == '}') { m_pos++; return obj; }

      while(true)
      {
         SkipWhitespace();
         CJsonValue *keyVal = ParseString();
         if(m_error || keyVal == NULL) { delete obj; if(keyVal != NULL) delete keyVal; return NULL; }
         string key = keyVal.m_string;
         delete keyVal;

         SkipWhitespace();
         if(!Consume(':')) { delete obj; return NULL; }

         CJsonValue *val = ParseValue();
         if(m_error) { delete obj; if(val != NULL) delete val; return NULL; }

         int n = ArraySize(obj.m_keys);
         ArrayResize(obj.m_keys, n + 1);
         ArrayResize(obj.m_values, n + 1);
         obj.m_keys[n] = key;
         obj.m_values[n] = val;

         SkipWhitespace();
         if(Peek() == ',') { m_pos++; continue; }
         if(Peek() == '}') { m_pos++; break; }
         m_error = true;
         delete obj;
         return NULL;
      }
      return obj;
   }

   CJsonValue       *ParseArray()
   {
      CJsonValue *arr = new CJsonValue();
      arr.m_type = JSON_ARRAY;
      Consume('[');
      SkipWhitespace();
      if(Peek() == ']') { m_pos++; return arr; }

      while(true)
      {
         CJsonValue *val = ParseValue();
         if(m_error) { delete arr; if(val != NULL) delete val; return NULL; }

         int n = ArraySize(arr.m_items);
         ArrayResize(arr.m_items, n + 1);
         arr.m_items[n] = val;

         SkipWhitespace();
         if(Peek() == ',') { m_pos++; continue; }
         if(Peek() == ']') { m_pos++; break; }
         m_error = true;
         delete arr;
         return NULL;
      }
      return arr;
   }

   CJsonValue       *ParseString()
   {
      if(!Consume('"')) return NULL;
      string result = "";
      while(true)
      {
         if(m_pos >= m_len) { m_error = true; return NULL; }
         ushort c = StringGetCharacter(m_text, m_pos);
         if(c == '"') { m_pos++; break; }
         if(c == '\\')
         {
            m_pos++;
            if(m_pos >= m_len) { m_error = true; return NULL; }
            ushort esc = StringGetCharacter(m_text, m_pos);
            switch(esc)
            {
               case '"':  result += "\""; break;
               case '\\': result += "\\"; break;
               case '/':  result += "/";  break;
               case 'b':  result += CharToString((uchar)8); break;
               case 'f':  result += CharToString((uchar)12); break;
               case 'n':  result += "\n"; break;
               case 'r':  result += "\r"; break;
               case 't':  result += "\t"; break;
               case 'u':
               {
                  if(m_pos + 4 >= m_len) { m_error = true; return NULL; }
                  string hex = StringSubstr(m_text, m_pos + 1, 4);
                  ushort code = (ushort)StringToInteger("0x" + hex);
                  result += ShortToString(code);
                  m_pos += 4;
                  break;
               }
               default: m_error = true; return NULL;
            }
            m_pos++;
         }
         else
         {
            result += ShortToString(c);
            m_pos++;
         }
      }
      CJsonValue *v = new CJsonValue();
      v.m_type = JSON_STRING;
      v.m_string = result;
      return v;
   }

   CJsonValue       *ParseNumber()
   {
      int start = m_pos;
      if(Peek() == '-') m_pos++;
      while(m_pos < m_len && Peek() >= '0' && Peek() <= '9') m_pos++;
      if(Peek() == '.')
      {
         m_pos++;
         while(m_pos < m_len && Peek() >= '0' && Peek() <= '9') m_pos++;
      }
      if(Peek() == 'e' || Peek() == 'E')
      {
         m_pos++;
         if(Peek() == '+' || Peek() == '-') m_pos++;
         while(m_pos < m_len && Peek() >= '0' && Peek() <= '9') m_pos++;
      }
      string token = StringSubstr(m_text, start, m_pos - start);
      if(token == "" || token == "-") { m_error = true; return NULL; }
      CJsonValue *v = new CJsonValue();
      v.m_type = JSON_NUMBER;
      v.m_number = StringToDouble(token);
      return v;
   }

   CJsonValue       *ParseBoolLiteral()
   {
      CJsonValue *v = new CJsonValue();
      v.m_type = JSON_BOOL;
      if(MatchLiteral("true")) { v.m_bool = true; return v; }
      if(MatchLiteral("false")) { v.m_bool = false; return v; }
      m_error = true;
      delete v;
      return NULL;
   }

   CJsonValue       *ParseNullLiteral()
   {
      if(MatchLiteral("null"))
      {
         CJsonValue *v = new CJsonValue();
         v.m_type = JSON_NULL;
         return v;
      }
      m_error = true;
      return NULL;
   }

public:
   // Returns NULL on parse failure (malformed input). Caller owns the
   // returned tree and must delete it.
   CJsonValue       *Parse(const string text)
   {
      m_text = text;
      m_len = StringLen(text);
      m_pos = 0;
      m_error = false;

      CJsonValue *root = ParseValue();
      if(m_error) { if(root != NULL) delete root; return NULL; }
      SkipWhitespace();
      return root;
   }
};

// --- Flat JSON object writer for outgoing POST bodies -----------------
// All EA -> backend request bodies are single-level objects of scalar
// fields, so a full generic writer isn't needed.
class CJsonWriter
{
private:
   string            m_body;
   bool              m_first;

   string            Escape(const string s)
   {
      string out = "";
      int len = StringLen(s);
      for(int i = 0; i < len; i++)
      {
         ushort c = StringGetCharacter(s, i);
         if(c == '"') out += "\\\"";
         else if(c == '\\') out += "\\\\";
         else if(c == '\n') out += "\\n";
         else if(c == '\r') out += "\\r";
         else if(c == '\t') out += "\\t";
         else out += ShortToString(c);
      }
      return out;
   }

   void              Prefix(const string key)
   {
      if(!m_first) m_body += ",";
      m_first = false;
      m_body += "\"" + Escape(key) + "\":";
   }

public:
                     CJsonWriter() { Reset(); }

   void              Reset() { m_body = "{"; m_first = true; }

   void              AddString(const string key, const string value)
   {
      Prefix(key);
      m_body += "\"" + Escape(value) + "\"";
   }

   void              AddNumber(const string key, const double value)
   {
      Prefix(key);
      m_body += DoubleToString(value, 8);
   }

   void              AddBool(const string key, const bool value)
   {
      Prefix(key);
      m_body += value ? "true" : "false";
   }

   void              AddNull(const string key)
   {
      Prefix(key);
      m_body += "null";
   }

   // For a nullable numeric field: value present -> number, else -> null.
   void              AddNullableNumber(const string key, const bool hasValue, const double value)
   {
      if(hasValue) AddNumber(key, value);
      else AddNull(key);
   }

   string            ToString()
   {
      return m_body + "}";
   }
};

#endif // SC_JSON_MQH
