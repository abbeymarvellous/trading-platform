<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('trade_logs', function (Blueprint $table) {
            $table->enum('status', ['open', 'closed_tp', 'closed_sl', 'cancelled', 'failed', 'closed_manually'])->default('open')->change();
            $table->string('ticket_id')->nullable()->change();
            $table->decimal('lot_size', 10, 2)->nullable()->change();
            $table->decimal('open_price', 18, 8)->nullable()->change();
        });
    }

    public function down(): void
    {
        Schema::table('trade_logs', function (Blueprint $table) {
            $table->decimal('open_price', 18, 8)->nullable(false)->change();
            $table->decimal('lot_size', 10, 2)->nullable(false)->change();
            $table->string('ticket_id')->nullable(false)->change();
            $table->enum('status', ['open', 'closed_tp', 'closed_sl', 'cancelled'])->default('open')->change();
        });
    }
};
