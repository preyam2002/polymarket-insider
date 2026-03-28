#include <iostream>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>
#include <chrono>
#include "detector.hpp"

using namespace polymarket;

void print_result(const DetectionResult& r) {
    std::cout << "\n========================================\n";
    std::cout << "Wallet: " << r.wallet_address << "\n";
    std::cout << "----------------------------------------\n";
    std::cout << "Insider: " << (r.is_insider ? "YES" : "NO") << "\n";
    std::cout << "Probability: " << (r.probability * 100) << "%\n";
    std::cout << "----------------------------------------\n";
    std::cout << "Scores:\n";
    std::cout << "  Wallet Age:     " << (r.wallet_age_score * 100) << "%\n";
    std::cout << "  Trade Size:     " << (r.trade_size_score * 100) << "%\n";
    std::cout << "  Timing:         " << (r.timing_score * 100) << "%\n";
    std::cout << "  Concentration:  " << (r.concentration_score * 100) << "%\n";
    std::cout << "----------------------------------------\n";
    std::cout << "Details:\n";
    std::cout << "  Wallet Age:     " << r.wallet_age_hours << " hours\n";
    std::cout << "  Trade Size:     $" << r.trade_size_usd << "\n";
    std::cout << "  Time to Res:    " << r.time_before_resolution_hours << " hours\n";
    std::cout << "  Markets:        " << r.market_count << "\n";
    
    if (!r.flags.empty()) {
        std::cout << "----------------------------------------\n";
        std::cout << "Flags:\n";
        for (const auto& f : r.flags) {
            std::cout << "  - " << f << "\n";
        }
    }
    std::cout << "========================================\n";
}

DetectionResult parse_json_detection(const std::string& json) {
    DetectionResult r;
    
    size_t addr_pos = json.find("\"wallet_address\":\"");
    if (addr_pos != std::string::npos) {
        addr_pos += 17;
        size_t end = json.find("\"", addr_pos);
        r.wallet_address = json.substr(addr_pos, end - addr_pos);
    }
    
    size_t age_pos = json.find("\"wallet_age_hours\":");
    if (age_pos != std::string::npos) {
        age_pos += 19;
        size_t end = json.find_first_of(",}", age_pos);
        r.wallet_age_hours = std::stod(json.substr(age_pos, end - age_pos));
    }
    
    return r;
}

int main(int argc, char* argv[]) {
    if (argc < 2) {
        std::cout << "Usage: " << argv[0] << " <wallet_address> [config_file]\n";
        std::cout << "   or: " << argv[0] << " --batch < json_file\n";
        std::cout << "   or: " << argv[0] << " --benchmark\n";
        return 1;
    }
    
    FastDetector detector;
    
    std::string config_path = "config/detector.conf";
    if (argc >= 3) {
        config_path = argv[2];
    }
    detector.load_config(config_path);
    
    std::string mode = argv[1];
    
    if (mode == "--benchmark") {
        std::cout << "Running benchmark...\n";
        
        std::vector<std::pair<std::string, WalletFeatures>> wallets;
        
        for (int i = 0; i < 10000; ++i) {
            std::string addr = "0x" + std::string(40, '0' + (i % 16));
            WalletFeatures f;
            f.wallet_age_hours = (i % 24);
            f.trade_count = 1 + (i % 10);
            f.unique_markets = 1 + (i % 3);
            f.total_volume_usd = 10000 + (i * 1000);
            f.max_trade_size = 5000 + (i * 100);
            f.avg_time_before_resolution_hours = 24 + (i % 72);
            
            wallets.push_back({addr, f});
        }
        
        auto start = std::chrono::high_resolution_clock::now();
        
        auto results = detector.detect_batch(wallets);
        
        auto end = std::chrono::high_resolution_clock::now();
        auto duration = std::chrono::duration_cast<std::chrono::microseconds>(end - start).count();
        
        std::cout << "Processed " << wallets.size() << " wallets in " << duration << " microseconds\n";
        std::cout << "Average per wallet: " << (duration / (double)wallets.size()) << " microseconds\n";
        std::cout << "Throughput: " << (wallets.size() * 1000000.0 / duration) << " detections/sec\n";
        
        int insiders = 0;
        for (const auto& r : results) {
            if (r.is_insider) insiders++;
        }
        std::cout << "Detected " << insiders << " potential insiders\n";
        
        return 0;
    }
    
    if (mode == "--batch") {
        std::string line;
        std::vector<std::pair<std::string, WalletFeatures>> wallets;
        
        while (std::getline(std::cin, line)) {
            if (line.empty()) continue;
            
            WalletFeatures f;
            std::string addr;
            
            std::istringstream iss(line);
            std::string token;
            while (std::getline(iss, token, ',')) {
                size_t eq = token.find('=');
                if (eq == std::string::npos) continue;
                
                std::string key = token.substr(0, eq);
                std::string val = token.substr(eq + 1);
                
                if (key == "wallet") addr = val;
                else if (key == "age") f.wallet_age_hours = std::stod(val);
                else if (key == "trades") f.trade_count = std::stoi(val);
                else if (key == "markets") f.unique_markets = std::stoi(val);
                else if (key == "volume") f.total_volume_usd = std::stod(val);
                else if (key == "max_trade") f.max_trade_size = std::stod(val);
                else if (key == "time_before") f.avg_time_before_resolution_hours = std::stod(val);
            }
            
            if (!addr.empty()) {
                wallets.push_back({addr, f});
            }
        }
        
        auto results = detector.detect_batch(wallets);
        
        for (const auto& r : results) {
            std::cout << r.wallet_address << "," 
                      << r.is_insider << "," 
                      << r.probability << "\n";
        }
        
        return 0;
    }
    
    std::string wallet_addr = argv[1];
    
    WalletFeatures features;
    features.wallet_age_hours = 2;
    features.trade_count = 3;
    features.unique_markets = 2;
    features.total_volume_usd = 75000;
    features.max_trade_size = 50000;
    features.avg_time_before_resolution_hours = 12;
    
    auto result = detector.detect(wallet_addr, features);
    print_result(result);
    
    return 0;
}
