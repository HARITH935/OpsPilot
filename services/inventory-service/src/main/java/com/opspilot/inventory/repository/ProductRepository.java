package com.opspilot.inventory.repository;

import com.opspilot.inventory.model.Product;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

// The key type is String because products are looked up by SKU. findById, existsById and saveAndFlush are inherited.
public interface ProductRepository extends JpaRepository<Product, String> {

    // SKU-2 before SKU-10: short SKUs first, equally long ones by text. Sorted only as text, SKU-10 would come second.
    // The SKU is unique, so two products never tie and pages stay stable
    @Query("select p from Product p order by length(p.sku), p.sku")
    Page<Product> findAllInSkuOrder(Pageable page);
}
