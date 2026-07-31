<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('pairs', function (Blueprint $table) {
            // Pre-existing gap, unrelated to this migration's own feature:
            // analyzer/config.py::_resolve_pair has always read
            // enabled_daily_pois_override/enabled_4h_pois_override off
            // each pair (falling back to the global default when unset),
            // but the columns backing them never existed on this table.
            // json, not decimal/string -- config.py's own comment expects
            // these "already decoded... a real list or None" via
            // Eloquent's array cast, not a JSON-encoded string like the
            // global settings store uses.
            $table->json('enabled_daily_pois_override')->nullable()->after('scob_stacking_risk_cap_pct_override');
            $table->json('enabled_4h_pois_override')->nullable()->after('enabled_daily_pois_override');
        });
    }

    public function down(): void
    {
        Schema::table('pairs', function (Blueprint $table) {
            $table->dropColumn(['enabled_daily_pois_override', 'enabled_4h_pois_override']);
        });
    }
};
