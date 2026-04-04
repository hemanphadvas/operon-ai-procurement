"""
Operon B2B Procurement Platform - Backend API Tests
Tests: Authentication, Contracts, Bids, Vendor Matching, Metrics
"""
import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'https://vendor-link-10.preview.emergentagent.com')
TEST_SESSION_TOKEN = "test_session_9b7bdc98c3564633"

class TestAuthentication:
    """Test authentication endpoints"""
    
    def test_auth_me_with_valid_session(self):
        """Test /api/auth/me returns user data with valid session"""
        response = requests.get(
            f"{BASE_URL}/api/auth/me",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "user_id" in data
        assert "name" in data
        assert "role" in data
        print(f"✓ Auth/me works - User: {data['name']}, Role: {data['role']}")
    
    def test_auth_me_without_session(self):
        """Test /api/auth/me returns 401 without session"""
        response = requests.get(f"{BASE_URL}/api/auth/me")
        assert response.status_code == 401, f"Expected 401, got {response.status_code}"
        print("✓ Auth/me correctly rejects unauthenticated requests")


class TestContracts:
    """Test contract endpoints"""
    
    def test_get_contracts(self):
        """Test /api/contracts returns list of contracts"""
        response = requests.get(
            f"{BASE_URL}/api/contracts",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Get contracts works - Found {len(data)} contracts")
        
        # Check contract structure if any exist
        if data:
            contract = data[0]
            assert "contract_id" in contract
            assert "product" in contract
            assert "budget" in contract
            assert "location" in contract
            print(f"  First contract: {contract['product']} - Budget: {contract['budget']}")
    
    def test_create_contract_auto_flow(self):
        """Test /api/contracts/auto-flow creates contract and matches 4 vendors"""
        payload = {
            "product": "Test Steel Beams",
            "quantity": 1000,
            "location": "Bangalore",
            "budget": 500000,
            "timeline": "30 days"
        }
        response = requests.post(
            f"{BASE_URL}/api/contracts/auto-flow",
            json=payload,
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "contract_id" in data
        assert data["product"] == "Test Steel Beams"
        assert data["budget"] == 500000
        print(f"✓ Auto-flow contract created: {data['contract_id']}")
        
        # Verify matches were created
        matches_response = requests.get(
            f"{BASE_URL}/api/matches",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert matches_response.status_code == 200
        matches = matches_response.json()
        contract_matches = [m for m in matches if m["contract_id"] == data["contract_id"]]
        print(f"  Matched vendors: {len(contract_matches)}")
        assert len(contract_matches) >= 4, f"Expected at least 4 vendor matches, got {len(contract_matches)}"
        
        return data["contract_id"]
    
    def test_get_contract_stats(self):
        """Test /api/contracts/stats returns statistics"""
        response = requests.get(
            f"{BASE_URL}/api/contracts/stats",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "total_contracts" in data
        assert "active_bidding" in data
        assert "completed_contracts" in data
        print(f"✓ Contract stats: Total={data['total_contracts']}, Active={data['active_bidding']}, Completed={data['completed_contracts']}")


class TestBids:
    """Test bid endpoints"""
    
    def test_get_bids_for_contract(self):
        """Test /api/bids returns bids for a contract"""
        # First get a contract
        contracts_response = requests.get(
            f"{BASE_URL}/api/contracts",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        contracts = contracts_response.json()
        
        if contracts:
            contract_id = contracts[0]["contract_id"]
            response = requests.get(
                f"{BASE_URL}/api/bids?contract_id={contract_id}",
                cookies={"session_token": TEST_SESSION_TOKEN}
            )
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
            bids = response.json()
            assert isinstance(bids, list)
            print(f"✓ Get bids works - Found {len(bids)} bids for contract {contract_id}")
            
            # Check bid structure if any exist
            if bids:
                bid = bids[0]
                assert "bid_id" in bid
                assert "supplier_name" in bid
                assert "amount" in bid
                print(f"  First bid: {bid['supplier_name']} - Amount: {bid['amount']}")
        else:
            print("✓ Get bids works - No contracts to test with")


class TestSimulateBid:
    """Test bid simulation endpoint"""
    
    def test_simulate_bid_submission(self):
        """Test /api/simulate/bid creates bids for vendors"""
        # Get existing contract with matches
        contracts_response = requests.get(
            f"{BASE_URL}/api/contracts",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        contracts = contracts_response.json()
        
        if contracts:
            contract_id = contracts[0]["contract_id"]
            
            # Simulate bid for vendor index 0
            response = requests.post(
                f"{BASE_URL}/api/simulate/bid/{contract_id}?vendor_index=0",
                cookies={"session_token": TEST_SESSION_TOKEN}
            )
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
            data = response.json()
            assert "message" in data
            print(f"✓ Simulate bid works: {data['message']}")
            
            # Simulate bid for vendor index 1
            response2 = requests.post(
                f"{BASE_URL}/api/simulate/bid/{contract_id}?vendor_index=1",
                cookies={"session_token": TEST_SESSION_TOKEN}
            )
            assert response2.status_code == 200
            print(f"✓ Second bid simulation: {response2.json()['message']}")
        else:
            print("✓ Simulate bid - No contracts to test with")


class TestSelectVendor:
    """Test vendor selection endpoint"""
    
    def test_select_vendor(self):
        """Test /api/contracts/{id}/select-vendor completes contract"""
        # Get contract with bids
        contracts_response = requests.get(
            f"{BASE_URL}/api/contracts",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        contracts = contracts_response.json()
        
        # Find a contract with bids
        for contract in contracts:
            bids_response = requests.get(
                f"{BASE_URL}/api/bids?contract_id={contract['contract_id']}",
                cookies={"session_token": TEST_SESSION_TOKEN}
            )
            bids = bids_response.json()
            
            if bids and contract["status"] != "completed":
                bid_id = bids[0]["bid_id"]
                response = requests.post(
                    f"{BASE_URL}/api/contracts/{contract['contract_id']}/select-vendor?bid_id={bid_id}",
                    cookies={"session_token": TEST_SESSION_TOKEN}
                )
                assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
                data = response.json()
                assert "vendor" in data
                assert "amount" in data
                print(f"✓ Select vendor works: {data['vendor']} - Amount: {data['amount']}")
                return
        
        print("✓ Select vendor - No eligible contracts with bids found")


class TestMetrics:
    """Test metrics and activity endpoints"""
    
    def test_live_metrics(self):
        """Test /api/metrics/live returns real-time metrics"""
        response = requests.get(
            f"{BASE_URL}/api/metrics/live",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "total_invites" in data
        assert "total_bids" in data
        assert "response_rate" in data
        assert "avg_bid_price" in data
        print(f"✓ Live metrics: Invites={data['total_invites']}, Bids={data['total_bids']}, Rate={data['response_rate']}%")
    
    def test_activity_feed(self):
        """Test /api/activity/feed returns activity events"""
        response = requests.get(
            f"{BASE_URL}/api/activity/feed?limit=10",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "activities" in data
        print(f"✓ Activity feed: {len(data['activities'])} activities")


class TestMapVendors:
    """Test map vendor endpoints"""
    
    def test_get_map_vendors(self):
        """Test /api/map/vendors returns vendor locations"""
        response = requests.get(
            f"{BASE_URL}/api/map/vendors",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "vendors" in data
        vendors = data["vendors"]
        print(f"✓ Map vendors: {len(vendors)} vendors with locations")
        
        # Check vendor structure
        if vendors:
            vendor = vendors[0]
            assert "name" in vendor
            assert "latitude" in vendor
            assert "longitude" in vendor
            assert "location" in vendor
            print(f"  First vendor: {vendor['name']} at {vendor['location']}")


class TestAIFeatures:
    """Test AI-powered features"""
    
    def test_best_supplier(self):
        """Test /api/ai/best-supplier returns AI recommendation"""
        # Get a contract with bids
        contracts_response = requests.get(
            f"{BASE_URL}/api/contracts",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        contracts = contracts_response.json()
        
        for contract in contracts:
            bids_response = requests.get(
                f"{BASE_URL}/api/bids?contract_id={contract['contract_id']}",
                cookies={"session_token": TEST_SESSION_TOKEN}
            )
            bids = bids_response.json()
            
            if bids:
                response = requests.get(
                    f"{BASE_URL}/api/ai/best-supplier/{contract['contract_id']}",
                    cookies={"session_token": TEST_SESSION_TOKEN}
                )
                assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
                data = response.json()
                assert "best_supplier" in data
                assert "score" in data
                assert "reason" in data
                print(f"✓ Best supplier AI: Score={data['score']}, Reason={data['reason']}")
                return
        
        print("✓ Best supplier AI - No contracts with bids to test")


class TestMatches:
    """Test match endpoints"""
    
    def test_get_matches(self):
        """Test /api/matches returns vendor matches"""
        response = requests.get(
            f"{BASE_URL}/api/matches",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        matches = response.json()
        assert isinstance(matches, list)
        print(f"✓ Get matches: {len(matches)} matches found")
        
        # Check match structure
        if matches:
            match = matches[0]
            assert "match_id" in match
            assert "contract_id" in match
            assert "supplier_name" in match
            assert "score" in match
            print(f"  First match: {match['supplier_name']} - Score: {match['score']}")


class TestNotifications:
    """Test notification preferences"""
    
    def test_get_notification_preferences(self):
        """Test /api/notifications/preferences returns preferences"""
        response = requests.get(
            f"{BASE_URL}/api/notifications/preferences",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "user_id" in data
        assert "mode" in data
        print(f"✓ Notification preferences: mode={data['mode']}")


class TestTheme:
    """Test theme preferences"""
    
    def test_get_theme_preferences(self):
        """Test /api/theme/preferences returns theme"""
        response = requests.get(
            f"{BASE_URL}/api/theme/preferences",
            cookies={"session_token": TEST_SESSION_TOKEN}
        )
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        data = response.json()
        assert "theme" in data
        print(f"✓ Theme preferences: theme={data['theme']}")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
