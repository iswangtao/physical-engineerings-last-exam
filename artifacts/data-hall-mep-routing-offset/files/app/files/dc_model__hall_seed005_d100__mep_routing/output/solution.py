import ifcopenshell
import ifcopenshell.api
import ifcopenshell.util
from ifcopenshell.util import element
import numpy as np
import os
import sys

# Set the IFC file path
ifc_file_path = sys.argv[1] if len(sys.argv) > 1 else 'output/model.ifc'

# Create a new IFC file
ifc_file = ifcopenshell.file(schema='IFC4')

# Define the project
project = ifcopenshell.api.run('root.create_entity', ifc_file, name='Project', ifc_class='IfcProject')

# Define the site
site = ifcopenshell.api.run('root.create_entity', ifc_file, name='Site', ifc_class='IfcSite')

# Define the building
building = ifcopenshell.api.run('root.create_entity', ifc_file, name='Building', ifc_class='IfcBuilding')

# Define the floor
floor = ifcopenshell.api.run('root.create_entity', ifc_file, name='Floor', ifc_class='IfcBuildingStorey')

# Add the spatial structure
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=site, elements=[building])
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=building, elements=[floor])

# Define the columns
for i in range(10):
    column = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'Column {i+1}', ifc_class='IfcColumn')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=column, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[column])

# Define the cabinets
for i in range(94):
    cabinet = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'Cabinet {i+1}', ifc_class='IfcFurniture')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=cabinet, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[cabinet])

# Define the CRAHs
for i in range(10):
    crah = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'CRAH {i+1}', ifc_class='IfcFurniture')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=crah, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[crah])

# Define the PDUs
for i in range(10):
    pdu = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'PDU {i+1}', ifc_class='IfcFurniture')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=pdu, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[pdu])

# Define the sprinkler heads
for i in range(104):
    sprinkler = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'Sprinkler {i+1}', ifc_class='IfcFurniture')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=sprinkler, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[sprinkler])

# Define the access floor
access_floor = ifcopenshell.api.run('root.create_entity', ifc_file, name='Access Floor', ifc_class='IfcCovering')
ifcopenshell.api.run('location.assign_object', ifc_file, product=access_floor, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[access_floor])

# Define the containment
containment = ifcopenshell.api.run('root.create_entity', ifc_file, name='Containment', ifc_class='IfcCovering')
ifcopenshell.api.run('location.assign_object', ifc_file, product=containment, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=floor, elements=[containment])

# Define the overhead services
# Telecom cable tray
tray = ifcopenshell.api.run('root.create_entity', ifc_file, name='Telecom Cable Tray', ifc_class='IfcCableCarrierSegment')
ifcopenshell.api.run('location.assign_object', ifc_file, product=tray, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))

# Power busway
busway = ifcopenshell.api.run('root.create_entity', ifc_file, name='Power Busway', ifc_class='IfcCableCarrierSegment')
ifcopenshell.api.run('location.assign_object', ifc_file, product=busway, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))

# Chilled water pipe
chw_pipe = ifcopenshell.api.run('root.create_entity', ifc_file, name='Chilled Water Pipe', ifc_class='IfcPipeSegment')
ifcopenshell.api.run('location.assign_object', ifc_file, product=chw_pipe, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))

# Route the services
# Telecom cable tray route
tray_route = []
for i in range(10):
    segment = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'Trunk {i+1}', ifc_class='IfcCableCarrierSegment')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=segment, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    tray_route.append(segment)

# Power busway route
busway_route = []
for i in range(10):
    segment = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'Trunk {i+1}', ifc_class='IfcCableCarrierSegment')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=segment, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    busway_route.append(segment)

# Chilled water pipe route
chw_route = []
for i in range(10):
    segment = ifcopenshell.api.run('root.create_entity', ifc_file, name=f'Trunk {i+1}', ifc_class='IfcPipeSegment')
    ifcopenshell.api.run('location.assign_object', ifc_file, product=segment, placement=ifcopenshell.util.placement.get_local_placement(np.eye(4)))
    chw_route.append(segment)

# Add the routes to the model
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=tray, elements=tray_route)
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=busway, elements=busway_route)
ifcopenshell.api.run('aggregate.add_to_container', ifc_file, container=chw_pipe, elements=chw_route)

# Save the IFC file
ifc_file.write(ifc_file_path)
