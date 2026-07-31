<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/**
 * The Python analyzer authenticates with a single shared bearer token
 * (ANALYZER_API_TOKEN) rather than a per-user Sanctum token -- there is only
 * ever one trusted internal caller for these endpoints, not many end users.
 */
class AuthenticateAnalyzer
{
    public function handle(Request $request, Closure $next): Response
    {
        $expected = (string) config('services.analyzer.token');
        $provided = (string) $request->bearerToken();

        if ($expected === '' || ! hash_equals($expected, $provided)) {
            return response()->json(['message' => 'Unauthenticated.'], 401);
        }

        return $next($request);
    }
}
