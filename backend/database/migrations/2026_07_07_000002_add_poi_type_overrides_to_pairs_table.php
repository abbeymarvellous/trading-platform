<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('pairs', function (Blueprint $table) {
            // Null means "use the global platform_settings default" -- same
            // pattern as the other *_override columns on this table.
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
