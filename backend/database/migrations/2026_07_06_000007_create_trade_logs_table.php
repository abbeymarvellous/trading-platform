<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('trade_logs', function (Blueprint $table) {
            $table->id();
            $table->foreignId('subscriber_id')->constrained()->cascadeOnDelete();
            $table->foreignId('signal_id')->constrained()->cascadeOnDelete();
            $table->foreignId('licensed_account_id')->constrained()->cascadeOnDelete();
            $table->string('ticket_id');
            $table->decimal('lot_size', 10, 2);
            $table->decimal('open_price', 18, 8);
            $table->decimal('close_price', 18, 8)->nullable();
            $table->enum('status', ['open', 'closed_tp', 'closed_sl', 'cancelled'])->default('open');
            $table->timestamp('opened_at');
            $table->timestamp('closed_at')->nullable();
            $table->decimal('suggested_extended_tp', 18, 8)->nullable();
            $table->decimal('confirmed_tp', 18, 8)->nullable();
            $table->boolean('tp_update_pending')->default(false);
            $table->timestamps();

            $table->index(['licensed_account_id', 'tp_update_pending']);
            $table->index(['licensed_account_id', 'status']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('trade_logs');
    }
};
