<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('subscriber_settings', function (Blueprint $table) {
            $table->id();
            $table->foreignId('subscriber_id')->unique()->constrained()->cascadeOnDelete();
            $table->enum('risk_mode', ['fixed_lot', 'percentage'])->default('percentage');
            $table->decimal('risk_value', 8, 2)->default(1);
            $table->boolean('allow_scob_addons')->default(true);
            $table->boolean('allow_continuation_entries')->default(true);
            $table->boolean('allow_multi_pair_positions')->default(true);
            $table->decimal('max_total_risk_pct', 5, 2)->nullable();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('subscriber_settings');
    }
};
